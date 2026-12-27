"""可复现离线评测框架：所有指标均由真实系统运行计算，禁止伪造。"""
from __future__ import annotations

import csv
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.agent.graph import build_agent_graph, thread_id
from app.agent.state import initial_state
from app.core.config import Settings, get_settings
from app.core.ids import new_id
from app.database.base import Base
from app.database.seed import seed_mock_users
from app.llm import LLMClient
from app.rag.pipeline import DOCUMENTS_DIR, RAGPipeline, dcg_at_k, ndcg_at_k
from app.rag.tokenizer import tokenize
from app.tools.base import Tool, ToolContext
from app.tools.defaults import build_default_registry
from app.tools.mock_data import MockBusinessDB
from app.tools.registry import ToolRegistry
import app.database.models  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "data" / "evaluation"


class FlakyQueryOrderProxy(Tool):
    """评测用瞬态故障注入代理：首次调用抛错，随后委托真实工具。"""

    def __init__(self, real: Tool):
        import copy

        self.real = real
        self.spec = copy.deepcopy(real.spec)
        self.spec.idempotent = False  # 故障注入用例必须真实执行，不受历史幂等缓存影响
        self.failed = False

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        if not self.failed:
            self.failed = True
            raise RuntimeError("模拟上游瞬时故障（评测注入）")
        return self.real.execute(arguments, context)

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return self.real.verify_result(result, arguments)


def _evaluation_environment(tmp_dir: Path) -> tuple[RAGPipeline, MockBusinessDB, Any]:
    """为每个评测批次建立完全隔离的内存数据库与模拟业务状态。"""
    import app.agent.checkpoint as ckpt_mod
    import app.database.session as db_session
    import app.rag.pipeline as rag_mod
    import app.tools.business as business_mod
    import app.tools.mock_data as mock_data_mod

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        seed_mock_users(db)

    orig_engine = db_session.get_engine
    orig_factory = db_session.get_session_factory
    orig_checkpointer = ckpt_mod.get_checkpointer
    orig_mock_state = mock_data_mod.STATE_PATH
    orig_mock_db = mock_data_mod._MOCK_DB
    orig_business_mock = business_mod.get_mock_db
    orig_rag_pipeline = rag_mod.get_rag_pipeline
    orig_business_rag = business_mod.get_rag_pipeline
    engine_ref = lambda: engine
    factory_ref = lambda: factory
    import types

    modified: list[tuple[Any, str, Any]] = []
    for mod in list(sys.modules.values()):
        if not isinstance(mod, types.ModuleType) or not mod.__name__.startswith("app."):
            continue
        if getattr(mod, "get_engine", None) is orig_engine:
            modified.append((mod, "get_engine", mod.get_engine))
            mod.get_engine = engine_ref
        if getattr(mod, "get_session_factory", None) is orig_factory:
            modified.append((mod, "get_session_factory", mod.get_session_factory))
            mod.get_session_factory = factory_ref
    db_session.get_engine = engine_ref
    db_session.get_session_factory = factory_ref
    ckpt_mod.get_checkpointer = lambda: InMemorySaver()

    def restore() -> None:
        for mod, attr, value in modified:
            setattr(mod, attr, value)
        db_session.get_engine = orig_engine
        db_session.get_session_factory = orig_factory
        ckpt_mod.get_checkpointer = orig_checkpointer
        mock_data_mod.STATE_PATH = orig_mock_state
        mock_data_mod._MOCK_DB = orig_mock_db
        business_mod.get_mock_db = orig_business_mock
        rag_mod.get_rag_pipeline = orig_rag_pipeline
        business_mod.get_rag_pipeline = orig_business_rag
        if hasattr(orig_rag_pipeline, "cache_clear"):
            orig_rag_pipeline.cache_clear()

    mock_db = MockBusinessDB(state_path=tmp_dir / "mock_state.json")
    mock_data_mod.STATE_PATH = tmp_dir / "mock_state.json"
    mock_data_mod._MOCK_DB = mock_db
    business_mod.get_mock_db = lambda: mock_db

    rag_mod.get_rag_pipeline.cache_clear()
    pipeline = RAGPipeline(get_settings(), db=factory())
    pipeline.ingest_directory(DOCUMENTS_DIR, incremental=True)
    rag_mod.get_rag_pipeline = lambda: pipeline
    business_mod.get_rag_pipeline = lambda: pipeline
    return pipeline, mock_db, restore


def _retrieval_metrics(retrieved: list[str], relevant: set[str]) -> tuple[float, float, float]:
    hits_at_5 = sum(1 for cid in retrieved[:5] if cid in relevant)
    recall = hits_at_5 / max(1, min(len(relevant), 5))
    first = next((i + 1 for i, cid in enumerate(retrieved) if cid in relevant), None)
    mrr = 1.0 / first if first else 0.0
    rels = [1.0 if cid in relevant else 0.0 for cid in retrieved]
    ideal = dcg_at_k(sorted(rels, reverse=True), 10)
    return recall, mrr, (ndcg_at_k(rels, 10) if ideal > 0 else 0.0)


def run_evaluation(cases: list[dict[str, Any]], *, settings: Settings | None = None, out_dir: Path | None = None) -> dict[str, Any]:
    import tempfile

    settings = settings or get_settings()
    out = out_dir or EVAL_DIR
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="eap_eval_") as td:
        pipeline, _, restore = _evaluation_environment(Path(td))
        llm = LLMClient(settings)
        rows: list[dict[str, Any]] = []

        recalls, mrrs, ndcgs = [], [], []
        intent_correct = 0
        tool_sel_correct = 0
        tool_sel_total = 0
        arg_correct = 0
        arg_total = 0
        completed = 0
        grounded_scores: list[float] = []
        keyword_covered = 0
        keyword_total = 0
        recovery_total = 0
        recovery_ok = 0
        total_tokens = 0
        latencies: list[float] = []
        approvals_triggered = 0

        for case in cases:
            started = time.perf_counter()
            registry: ToolRegistry = build_default_registry()
            proxy: FlakyQueryOrderProxy | None = None
            if case.get("inject_transient_failure"):
                real = registry.get("query_order")
                assert real is not None
                proxy = FlakyQueryOrderProxy(real)
                registry.register(proxy)
            graph = build_agent_graph(llm, registry=registry, checkpointer=InMemorySaver(), settings=settings)
            session = new_id("eval_sess")
            state = initial_state(session, case["user_id"], case["query"], trace_id=case["id"])
            result = graph.invoke(
                state,
                config={"configurable": {"thread_id": thread_id(case["user_id"], session)}, "recursion_limit": settings.AGENT_RECURSION_LIMIT},
            )
            if result.get("status") == "awaiting_approval":
                approvals_triggered += 1
                result = graph.invoke(
                    Command(resume={"decision": "approved"}),
                    config={"configurable": {"thread_id": thread_id(case["user_id"], session)}, "recursion_limit": settings.AGENT_RECURSION_LIMIT},
                )
            latency_ms = round((time.perf_counter() - started) * 1000, 3)
            latencies.append(latency_ms)

            # 检索指标（真实检索）
            if case["relevant_chunk_ids"]:
                hits = pipeline.retrieve(case["query"], top_k=10, strategy="hybrid_rerank", rewrite=False)
                r, m, n = _retrieval_metrics([h.chunk_id for h in hits], set(case["relevant_chunk_ids"]))
                recalls.append(r)
                mrrs.append(m)
                ndcgs.append(n)

            intent_ok = result.get("intent") == case["expected_intent"]
            intent_correct += int(intent_ok)
            plan = result.get("plan", [])
            planned_tools = [s["tool"] for s in plan]
            if case["expected_tools"]:
                tool_sel_total += 1
                tool_sel_correct += int(set(planned_tools) == set(case["expected_tools"]))
            for tool_name, expected in case.get("expected_args", {}).items():
                arg_total += 1
                matched = any(
                    s["tool"] == tool_name and all(s.get("args", {}).get(k) == v for k, v in expected.items())
                    for s in plan
                )
                arg_correct += int(matched)

            status = result.get("status")
            expected_status = case["expected_status"]
            task_ok = status == "completed" if expected_status in ("completed", "awaiting_approval") else status == expected_status
            completed += int(task_ok)
            if case.get("inject_transient_failure"):
                recovery_total += 1
                recovery_ok += int(task_ok and proxy is not None and proxy.failed)

            answer = result.get("final_answer", "")
            evidence = " ".join(str(r.get("data", {})) for r in result.get("tool_results", []) if r.get("status") == "ok")
            ans_tokens = set(tokenize(answer))
            ev_tokens = set(tokenize(evidence))
            if ans_tokens and ev_tokens:
                grounded_scores.append(len(ans_tokens & ev_tokens) / len(ans_tokens))
            if case["grounded_keywords"]:
                keyword_total += 1
                keyword_covered += int(all(k in answer for k in case["grounded_keywords"]))

            usage = result.get("usage", {})
            total_tokens += int(usage.get("total_tokens", 0))
            rows.append({
                "id": case["id"],
                "category": case["category"],
                "query": case["query"],
                "expected_intent": case["expected_intent"],
                "predicted_intent": result.get("intent"),
                "expected_tools": case["expected_tools"],
                "planned_tools": planned_tools,
                "expected_status": expected_status,
                "actual_status": status,
                "intent_ok": intent_ok,
                "tools_ok": set(planned_tools) == set(case["expected_tools"]) if case["expected_tools"] else None,
                "latency_ms": latency_ms,
                "answer": answer[:300],
            })

        cost_per_1k = settings.LLM_COST_PER_1K_TOKENS
        p50 = float(np.percentile(latencies, 50))
        p95 = float(np.percentile(latencies, 95))
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "seed": settings.EVAL_SEED,
            "case_count": len(cases),
            "provider": llm.provider_name,
            "model": settings.LLM_MODEL,
            "notice": (
                "所有指标由真实系统运行计算；使用真实大模型供应商与模拟业务数据，非伪造结果"
                if llm.provider_name != "mock"
                else "所有指标由真实系统运行计算；模拟数据/离线确定性模式，非伪造结果"
            ),
            "Intent Accuracy": round(intent_correct / len(cases), 4),
            "Retrieval Recall@5": round(float(np.mean(recalls)), 4) if recalls else 0.0,
            "MRR": round(float(np.mean(mrrs)), 4) if mrrs else 0.0,
            "NDCG@10": round(float(np.mean(ndcgs)), 4) if ndcgs else 0.0,
            "Tool Selection Accuracy": round(tool_sel_correct / max(1, tool_sel_total), 4),
            "Tool Argument Accuracy": round(arg_correct / arg_total, 4) if arg_total else None,
            "Task Completion Rate": round(completed / len(cases), 4),
            "Groundedness": round(float(np.mean(grounded_scores)), 4) if grounded_scores else None,
            "Grounded Keyword Coverage": round(keyword_covered / keyword_total, 4) if keyword_total else None,
            "Failure Recovery Rate": round(recovery_ok / recovery_total, 4) if recovery_total else None,
            "P50 Latency (ms)": round(p50, 2),
            "P95 Latency (ms)": round(p95, 2),
            "Token Usage": total_tokens,
            "Cost per Task": round((total_tokens / 1000) * cost_per_1k / len(cases), 6),
            "cost_per_1k_tokens_config": cost_per_1k,
            "approvals_triggered": approvals_triggered,
            "evaluation_retrieval_cases": len(recalls),
            "evaluation_recovery_cases": recovery_total,
        }
        (out / "eval_results.json").write_text(json.dumps({"summary": summary, "cases": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
        with (out / "eval_results.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        restore()
        return summary
