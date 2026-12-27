"""人工审批服务：审批请求创建、一次性决策与审计。"""
from __future__ import annotations

from typing import Any

from app.core.errors import NotFoundError, ValidationError
from app.database.repository import Repository
from app.database.session import get_session_factory
from app.security.redaction import redact_dict


class ApprovalService:
    @staticmethod
    def request_approval(user_id: str, session_id: str, run_id: str, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        with get_session_factory()() as db:
            repo = Repository(db)
            approval = repo.create_approval(run_id, user_id, tool_name, redact_dict(arguments))
            # create_approval 未设置 session_id，单独更新
            approval.session_id = session_id
            db.commit()
            repo.add_audit(user_id, "approval_requested", resource=tool_name, decision="pending", details={"approval_id": approval.id, "session_id": session_id})
            return {"approval_id": approval.id, "tool": tool_name, "arguments": redact_dict(arguments), "session_id": session_id, "run_id": run_id}

    @staticmethod
    def pending(user_id: str) -> list[dict[str, Any]]:
        with get_session_factory()() as db:
            return [
                {
                    "approval_id": a.id,
                    "run_id": a.run_id,
                    "session_id": a.session_id,
                    "tool": a.tool_name,
                    "arguments": a.arguments_json,
                    "status": a.status,
                    "created_at": str(a.created_at),
                }
                for a in Repository(db).list_pending_approvals(user_id)
            ]

    @staticmethod
    def decide(user_id: str, approval_id: str, decision: str) -> dict[str, Any]:
        if decision not in ("approved", "rejected"):
            raise ValidationError("审批决策必须是 approved 或 rejected")
        with get_session_factory()() as db:
            repo = Repository(db)
            approval = repo.get_approval(user_id, approval_id)
            if approval is None:
                raise NotFoundError("审批请求不存在或不属于当前用户")
            try:
                updated = repo.decide_approval(user_id, approval_id, decision)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            assert updated is not None
            repo.add_audit(user_id, "approval_decided", resource=updated.tool_name, decision=decision, details={"approval_id": approval_id})
            return {
                "approval_id": updated.id,
                "session_id": updated.session_id,
                "run_id": updated.run_id,
                "tool": updated.tool_name,
                "decision": updated.decision,
                "status": updated.status,
            }
