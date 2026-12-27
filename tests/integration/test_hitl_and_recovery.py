"""Phase 07 人工审批、中断恢复、审计与失败重试端到端测试。"""
from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agent.checkpoint import SqliteSaver
from app.agent.graph import build_agent_graph, invoke_agent, thread_id
from app.agent.state import initial_state
from app.core.config import Settings
from app.core.ids import new_id
from app.database.repository import Repository
from app.database.session import get_session_factory
from app.llm import LLMClient
from app.main import create_app
from app.tools.base import Tool, ToolContext, ToolSpec
from app.tools.defaults import build_default_registry
from app.tools.registry import ToolRegistry


def test_scenario3_full_approval_api_flow_and_audit():
    client = TestClient(create_app())
    sid = new_id("s3_api")
    resp = client.post(
        "/api/v1/chat",
        json={"message": "我要申请退款 ORD-3002，金额 2500 元", "session_id": sid},
        headers={"X-User-Id": "u_demo"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "awaiting_approval"
    approval_id = body["pending_approval"]["approval_id"]
    assert approval_id.startswith("appr_")

    pending = client.get("/api/v1/approvals/pending", headers={"X-User-Id": "u_demo"}).json()["items"]
    assert any(p["approval_id"] == approval_id for p in pending)
    assert client.get("/api/v1/approvals/pending", headers={"X-User-Id": "u_alice"}).json()["items"] == []

    decided = client.post(f"/api/v1/approvals/{approval_id}/decide", json={"decision": "approved"}, headers={"X-User-Id": "u_demo"})
    assert decided.status_code == 200
    assert decided.json()["status"] == "completed"
    assert "RF_" in decided.json()["answer"]
    # 一次性决策：重复决策被拒绝
    assert client.post(f"/api/v1/approvals/{approval_id}/decide", json={"decision": "approved"}, headers={"X-User-Id": "u_demo"}).status_code == 422
    audit = client.get("/api/v1/audit-logs", headers={"X-User-Id": "u_demo"}).json()
    assert any(a["action"] == "approval_decided" for a in audit)


def test_scenario5_restart_recovery_without_duplicate_business_op(tmp_path):
    """模拟服务重启：使用文件型 SQLite Checkpoint 恢复中断任务，不重复执行已成功写操作。"""
    db_file = tmp_path / "checkpoint.db"
    conn = sqlite3.connect(db_file, check_same_thread=False)
    saver = SqliteSaver(conn)
    settings = Settings(LLM_PROVIDER="mock", CHECKPOINT_BACKEND="sqlite")

    class CountingRefund(Tool):
        spec = ToolSpec(
            name="create_refund",
            description="模拟退款",
            parameters={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
            required_permission="refund:create",
            sensitive=True,
        )

        def __init__(self):
            self.calls = 0

        def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
            self.calls += 1
            return {"mock_data": True, "refund_id": f"RF_RECOVER_{self.calls}", "amount": 100}

    tool = CountingRefund()
    registry = ToolRegistry()
    registry.register(tool)
    graph_a = build_agent_graph(LLMClient(settings), registry=registry, checkpointer=saver, settings=settings)
    session = new_id("s5")
    paused = graph_a.invoke(
        initial_state(session, "u_alice", "我要申请退款 ORD-5555", trace_id="tr_s5"),
        config={"configurable": {"thread_id": thread_id("u_alice", session)}, "recursion_limit": 20},
    )
    assert paused["status"] == "awaiting_approval"
    assert tool.calls == 0

    # 模拟服务重启：完全重建 graph（新进程内对象），共享同一 SQLite checkpoint
    tool_after = CountingRefund()
    registry_after = ToolRegistry()
    registry_after.register(tool_after)
    conn2 = sqlite3.connect(db_file, check_same_thread=False)
    graph_b = build_agent_graph(LLMClient(settings), registry=registry_after, checkpointer=SqliteSaver(conn2), settings=settings)
    from langgraph.types import Command

    resumed = graph_b.invoke(
        Command(resume={"decision": "approved"}),
        config={"configurable": {"thread_id": thread_id("u_alice", session)}, "recursion_limit": 20},
    )
    assert resumed["status"] == "completed"
    assert tool_after.calls == 1
    assert "RF_RECOVER_1" in resumed["final_answer"]

    # 再次以相同参数执行：DB 幂等机制拦截，不重复创建退款
    replay = registry_after.dispatch("create_refund", {"order_id": "ORD-5555", "reason": "用户申请退款"}, ToolContext(user_id="u_alice", approval_decision="approved"))
    assert replay.ok and replay.idempotent_replay and tool_after.calls == 1
    conn.close()
    conn2.close()


def test_scenario4_controlled_retry_and_failure_report():
    class FlakyPolicyTool(Tool):
        spec = ToolSpec(
            name="query_refund_policy",
            description="模拟偶发失败政策工具",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            required_permission="policy:read",
            idempotent=False,
            max_retries=1,
        )

        def __init__(self):
            self.calls = 0

        def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
            self.calls += 1
            if self.calls < 2:
                raise RuntimeError("模拟上游临时不可用")
            return {"mock_data": True, "documents": [{"doc_name": "refund_policy.md", "version": 1, "chunk_index": 0, "text": "七天无理由退款条件", "doc_id": "d1", "chunk_id": "c1", "score": 0.9, "rank": 1}], "citations": [{"index": 1, "doc_name": "refund_policy.md", "chunk_id": "c1"}]}

    tool = FlakyPolicyTool()
    registry = ToolRegistry()
    registry.register(tool)
    settings = Settings(LLM_PROVIDER="mock", CHECKPOINT_BACKEND="sqlite")
    graph = build_agent_graph(LLMClient(settings), registry=registry, settings=settings)
    session = new_id("s4")
    result = graph.invoke(
        initial_state(session, "u_alice", "查询退款政策", trace_id="tr_s4"),
        config={"configurable": {"thread_id": thread_id("u_alice", session)}, "recursion_limit": 20},
    )
    assert result["status"] == "completed"
    assert tool.calls == 2
    assert "七天无理由退款" in result["final_answer"]
    with get_session_factory()() as db:
        logs = Repository(db).list_tool_logs("u_alice")
    assert any(l.status == "retry" and l.tool_name == "query_refund_policy" for l in logs)
