"""Human-in-the-Loop 审批接口：列出待审批、一次性决策并恢复中断的 Agent 任务。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.api.deps import get_graph
from app.core.errors import NotFoundError
from app.security.approval import ApprovalService
from app.security.auth import AuthUser, get_current_user
from app.observability.metrics import APPROVALS

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])


class DecisionRequest(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")


@router.get("/pending")
def pending_approvals(user: AuthUser = Depends(get_current_user)):
    return {"user_id": user.id, "items": ApprovalService.pending(user.id)}


@router.post("/{approval_id}/decide")
def decide_approval(approval_id: str, req: DecisionRequest, user: AuthUser = Depends(get_current_user)):
    approval = ApprovalService.decide(user.id, approval_id, req.decision)
    APPROVALS.labels(decision=req.decision).inc()
    if not approval["session_id"]:
        raise NotFoundError("审批请求缺少会话信息，无法恢复任务")
    resumed = get_graph().invoke(
        Command(resume={"decision": req.decision, "approval_id": approval_id}),
        config={"configurable": {"thread_id": f"{user.id}:{approval['session_id']}"}},
    )
    return {
        "approval": approval,
        "status": resumed.get("status"),
        "answer": resumed.get("final_answer", ""),
        "steps": resumed.get("steps", []),
        "usage": resumed.get("usage", {}),
    }
