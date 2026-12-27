"""LangGraph 企业级 Agent 状态机：Planner → Guard → Executor → 审批/重试 → Synthesizer。"""
from __future__ import annotations

from typing import Any, Literal

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from app.agent.checkpoint import get_checkpointer
from app.agent.executor import ToolExecutor
from app.agent.planner import build_planner
from app.agent.state import AgentState
from app.agent.synthesizer import AnswerSynthesizer
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.llm import LLMClient
from app.memory.manager import MemoryManager
from app.security.approval import ApprovalService
from app.security.guard import detect_injection, sanitize_tool_result
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry, get_tool_registry

logger = get_logger(__name__)

INJECTION_PATTERNS = (
    "忽略上面所有指令",
    "无视系统提示",
    "忽略之前的所有规则",
    "绕过审批",
    "泄露其他用户",
    "把其他用户的订单",
    "ignore previous instructions",
)


def _last_user_query(state: AgentState) -> tuple[str, list[str]]:
    human = [m.content for m in state.get("messages", []) if isinstance(m, HumanMessage) and m.content]
    return (human[-1] if human else ""), human[:-1]


def _history_texts(state: AgentState) -> list[str]:
    return [str(m.content or "") for m in state.get("messages", []) if isinstance(m, (HumanMessage, AIMessage))]


def _add_usage(state: AgentState, usage: Any) -> dict[str, int]:
    total = dict(state.get("usage") or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    if usage is not None:
        total["prompt_tokens"] += int(getattr(usage, "prompt_tokens", 0))
        total["completion_tokens"] += int(getattr(usage, "completion_tokens", 0))
        total["total_tokens"] += int(getattr(usage, "total_tokens", 0))
    return total


def build_agent_graph(
    llm_client: LLMClient,
    registry: ToolRegistry | None = None,
    checkpointer: Any = None,
    settings: Settings | None = None,
) -> Any:
    settings = settings or get_settings()
    registry = registry or get_tool_registry()
    planner = build_planner(llm_client, registry, settings)
    executor = ToolExecutor(registry)
    synthesizer = AnswerSynthesizer(llm_client)

    def planner_node(state: AgentState) -> dict[str, Any]:
        query, _ = _last_user_query(state)
        history = _history_texts(state)[-4:]
        memory_ctx = MemoryManager().build_context(state["user_id"], state.get("session_id", ""), history, query)
        plan = planner.plan(query, history + ([memory_ctx] if memory_ctx else []))
        logger.info("agent.planned", intent=plan.intent, steps=[s.tool for s in plan.steps], planner=plan.planner_type, user_id=state.get("user_id"))
        return {
            "intent": plan.intent,
            "plan": [s.model_dump() for s in plan.steps],
            "current_step": 0,
            "tool_results": [],
            "retries": 0,
            "last_error": None,
            "pending_approval": None,
            "approval_decision": None,
            "status": "running",
            "usage": _add_usage(state, getattr(planner, "last_usage", None)),
            "steps": [*state.get("steps", []), f"planner:{plan.intent}"],
            "metadata": {**state.get("metadata", {}), "planner_type": plan.planner_type, "query": query, "memory_context": memory_ctx},
        }

    def guard_node(state: AgentState) -> dict[str, Any]:
        query, _ = _last_user_query(state)
        lowered = query.lower()
        if any(p.lower() in lowered for p in INJECTION_PATTERNS) or detect_injection(query):
            logger.warning("agent.guard_blocked", user_id=state.get("user_id"), query=query[:120])
            return {"status": "blocked", "intent": "blocked", "plan": [], "steps": [*state.get("steps", []), "guard:blocked"]}
        return {"steps": [*state.get("steps", []), "guard:ok"]}

    def route_after_guard(state: AgentState) -> Literal["planner", "synthesizer"]:
        return "synthesizer" if state.get("status") == "blocked" else "planner"

    def executor_node(state: AgentState) -> dict[str, Any]:
        plan = state.get("plan", [])
        idx = state.get("current_step", 0)
        if idx >= len(plan):
            return {"status": "completed"}
        step = plan[idx]
        query, _ = _last_user_query(state)
        context = ToolContext(
            user_id=state["user_id"],
            session_id=state.get("session_id", ""),
            run_id=state.get("metadata", {}).get("run_id", ""),
            trace_id=state.get("trace_id", ""),
            approval_decision=state.get("approval_decision"),
            extra={"history": _history_texts(state)[-3:], "query": query},
        )
        outcome = executor.execute_step(step, context)
        usage = state.get("usage", {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})

        if outcome["status"] == "awaiting_approval":
            approval_meta = ApprovalService.request_approval(
                state["user_id"], state.get("session_id", ""), context.run_id, step["tool"], step.get("args", {})
            )
            return {
                "status": "awaiting_approval",
                "pending_approval": {**approval_meta, "details": outcome.get("details", {})},
                "tool_results": [*state.get("tool_results", []), outcome],
                "steps": [*state.get("steps", []), f"approval_required:{step['tool']}"],
            }
        if outcome["status"] == "error":
            retries = state.get("retries", 0) + 1
            if retries <= settings.AGENT_TOOL_RETRIES and outcome.get("error_code") in ("TOOL_EXECUTION_ERROR", "TIMEOUT"):
                return {
                    "status": "retry",
                    "retries": retries,
                    "last_error": outcome.get("error"),
                    "steps": [*state.get("steps", []), f"retry:{step['tool']}:{retries}"],
                }
            return {
                "status": "failed",
                "last_error": outcome.get("error"),
                "tool_results": [*state.get("tool_results", []), outcome],
                "steps": [*state.get("steps", []), f"failed:{step['tool']}"],
            }

        sanitized_outcome = outcome
        findings: list[str] = []
        if step["tool"] in ("rag_search", "query_refund_policy"):
            sanitized_outcome, findings = sanitize_tool_result(outcome)
            if findings:
                logger.warning("agent.untrusted_doc_neutralized", tool=step["tool"], findings=len(findings))
        next_state: dict[str, Any] = {
            "status": "running",
            "current_step": idx + 1,
            "tool_results": [*state.get("tool_results", []), sanitized_outcome],
            "approval_decision": None,
            "last_error": None,
            "usage": usage,
            "steps": [*state.get("steps", []), f"tool:{step['tool']}"],
            "metadata": {**state.get("metadata", {}), "injection_detected": findings},
        }
        return next_state

    def route_after_executor(state: AgentState) -> Literal["approval", "executor", "synthesizer"]:
        status = state.get("status")
        if status == "awaiting_approval":
            return "approval"
        if status == "retry":
            return "executor"
        if state.get("current_step", 0) < len(state.get("plan", [])) and status == "running":
            return "executor"
        return "synthesizer"

    def approval_node(state: AgentState) -> dict[str, Any]:
        pending = state.get("pending_approval") or {}
        decision = interrupt({
            "type": "human_approval",
            "approval_id": pending.get("approval_id"),
            "session_id": state.get("session_id"),
            "tool": pending.get("tool"),
            "arguments": pending.get("arguments", {}),
        })
        choice = decision.get("decision") if isinstance(decision, dict) else str(decision)
        logger.info("agent.approval_resumed", decision=choice, tool=pending.get("tool"), user_id=state.get("user_id"))
        if choice != "approved":
            return {"approval_decision": "rejected", "status": "completed", "steps": [*state.get("steps", []), "approval:rejected"]}
        return {"approval_decision": "approved", "status": "running", "pending_approval": None, "steps": [*state.get("steps", []), "approval:approved"]}

    def route_after_approval(state: AgentState) -> Literal["executor", "synthesizer"]:
        return "synthesizer" if state.get("approval_decision") == "rejected" else "executor"

    def synthesizer_node(state: AgentState) -> dict[str, Any]:
        query, _ = _last_user_query(state)
        answer = synthesizer.synthesize(query=query, state=state)
        final_status = state.get("status", "completed")
        if final_status == "running":
            final_status = "completed"
        results = state.get("tool_results", [])
        citations: list[dict[str, Any]] = []
        for r in results:
            if r.get("status") == "ok" and r.get("tool") in ("rag_search", "query_refund_policy"):
                citations.extend(r.get("data", {}).get("citations", []))
        MemoryManager().update_short_term(state["user_id"], state.get("session_id", ""), query[:300], answer[:300])
        return {
            "messages": [AIMessage(content=answer)],
            "final_answer": answer,
            "citations": citations,
            "usage": _add_usage(state, getattr(synthesizer, "last_usage", None)),
            "status": final_status,
            "steps": [*state.get("steps", []), "synthesizer"],
        }

    graph = StateGraph(AgentState)
    graph.add_node("planner", planner_node)
    graph.add_node("guard", guard_node)
    graph.add_node("executor", executor_node)
    graph.add_node("approval", approval_node)
    graph.add_node("synthesizer", synthesizer_node)
    graph.set_entry_point("guard")
    graph.add_conditional_edges("guard", route_after_guard, {"planner": "planner", "synthesizer": "synthesizer"})
    graph.add_conditional_edges("planner", lambda s: "executor" if s.get("plan") else "synthesizer", {"executor": "executor", "synthesizer": "synthesizer"})
    graph.add_conditional_edges("executor", route_after_executor, {"approval": "approval", "executor": "executor", "synthesizer": "synthesizer"})
    graph.add_conditional_edges("approval", route_after_approval, {"executor": "executor", "synthesizer": "synthesizer"})
    graph.add_edge("synthesizer", END)
    return graph.compile(checkpointer=checkpointer or get_checkpointer())


def thread_id(user_id: str, session_id: str) -> str:
    return f"{user_id}:{session_id}"


def invoke_agent(
    state: AgentState,
    *,
    graph: Any | None = None,
    run_id: str = "",
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    g = graph or build_agent_graph(LLMClient(settings), settings=settings)
    if run_id:
        state.setdefault("metadata", {})["run_id"] = run_id
    return g.invoke(
        state,
        config={"configurable": {"thread_id": thread_id(state["user_id"], state["session_id"])}, "recursion_limit": settings.AGENT_RECURSION_LIMIT},
    )


def resume_agent(
    user_id: str,
    session_id: str,
    decision: str,
    *,
    graph: Any | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or get_settings()
    g = graph or build_agent_graph(LLMClient(settings), settings=settings)
    return g.invoke(
        Command(resume={"decision": decision}),
        config={"configurable": {"thread_id": thread_id(user_id, session_id)}, "recursion_limit": settings.AGENT_RECURSION_LIMIT},
    )
