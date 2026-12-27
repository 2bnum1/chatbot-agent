"""LangGraph Agent 状态定义（后续阶段在此基础上扩展规划/执行/审批字段）。"""
from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    # 会话与身份
    session_id: str
    user_id: str
    trace_id: str
    messages: Annotated[list[BaseMessage], add_messages]

    # 任务执行（Phase 04+ 填充）
    intent: str
    plan: list[dict[str, Any]]
    current_step: int
    tool_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    retrieved_docs: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    retries: int
    last_error: str | None

    # 人工审批 / 中断恢复（Phase 07+ 填充）
    pending_approval: dict[str, Any] | None
    approval_decision: str | None
    status: str

    # 输出与计量
    final_answer: str
    usage: dict[str, int]
    steps: list[str]
    metadata: dict[str, Any]


def initial_state(session_id: str, user_id: str, user_input: str, trace_id: str = "") -> AgentState:
    from langchain_core.messages import HumanMessage

    return {
        "session_id": session_id,
        "user_id": user_id,
        "trace_id": trace_id,
        "messages": [HumanMessage(content=user_input)],
        "tool_calls": [],
        "tool_results": [],
        "retrieved_docs": [],
        "citations": [],
        "plan": [],
        "current_step": 0,
        "retries": 0,
        "last_error": None,
        "pending_approval": None,
        "approval_decision": None,
        "status": "running",
        "final_answer": "",
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "steps": [],
        "metadata": {},
    }
