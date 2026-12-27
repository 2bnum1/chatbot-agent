"""用户隔离的数据访问层：所有读写均强制带 user_id 条件。"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.security.redaction import redact_dict
from app.database.models import (
    ApprovalRequest,
    AuditLog,
    Conversation,
    MemoryItem,
    Message,
    TaskRun,
    ToolCallLog,
    User,
    utcnow,
)


class Repository:
    def __init__(self, db: Session):
        self.db = db

    # ---- 会话与消息 ----
    def create_conversation(self, user_id: str, session_id: str, title: str = "") -> Conversation:
        conv = Conversation(id=session_id, user_id=user_id, title=title[:256])
        self.db.merge(conv)
        self.db.commit()
        return conv

    def get_conversation(self, user_id: str, session_id: str) -> Conversation | None:
        return self.db.scalar(
            select(Conversation).where(Conversation.id == session_id, Conversation.user_id == user_id)
        )

    def list_conversations(self, user_id: str, limit: int = 50) -> list[Conversation]:
        return list(
            self.db.scalars(
                select(Conversation)
                .where(Conversation.user_id == user_id)
                .order_by(Conversation.updated_at.desc())
                .limit(limit)
            )
        )

    def add_message(self, user_id: str, session_id: str, role: str, content: str, meta: dict | None = None) -> Message:
        conv = self.get_conversation(user_id, session_id)
        if conv is None:
            conv = self.create_conversation(user_id, session_id)
        msg = Message(
            id=new_id("msg"),
            conversation_id=conv.id,
            user_id=user_id,
            role=role,
            content=content,
            meta=meta or {},
        )
        self.db.add(msg)
        conv.updated_at = utcnow()
        self.db.commit()
        return msg

    def list_messages(self, user_id: str, session_id: str, limit: int = 100) -> list[Message]:
        conv = self.get_conversation(user_id, session_id)
        if conv is None:
            return []
        return list(
            self.db.scalars(
                select(Message)
                .where(Message.conversation_id == conv.id, Message.user_id == user_id)
                .order_by(Message.created_at.asc())
                .limit(limit)
            )
        )

    # ---- 任务记录 ----
    def create_task_run(self, user_id: str, session_id: str, trace_id: str = "") -> TaskRun:
        run = TaskRun(id=new_id("run"), user_id=user_id, session_id=session_id, trace_id=trace_id)
        self.db.add(run)
        self.db.commit()
        return run

    def update_task_run(self, run_id: str, user_id: str, **fields: Any) -> TaskRun | None:
        run = self.db.scalar(select(TaskRun).where(TaskRun.id == run_id, TaskRun.user_id == user_id))
        if run is None:
            return None
        for key, value in fields.items():
            if hasattr(run, key):
                setattr(run, key, value)
        run.updated_at = utcnow()
        self.db.commit()
        return run

    def get_task_run(self, user_id: str, run_id: str) -> TaskRun | None:
        return self.db.scalar(select(TaskRun).where(TaskRun.id == run_id, TaskRun.user_id == user_id))

    def list_task_runs(self, user_id: str, session_id: str | None = None, limit: int = 50) -> list[TaskRun]:
        stmt = select(TaskRun).where(TaskRun.user_id == user_id)
        if session_id:
            stmt = stmt.where(TaskRun.session_id == session_id)
        return list(self.db.scalars(stmt.order_by(TaskRun.created_at.desc()).limit(limit)))

    # ---- 工具调用日志与幂等 ----
    def get_tool_log_by_idempotency_key(self, user_id: str, tool_name: str, key: str) -> ToolCallLog | None:
        return self.db.scalar(
            select(ToolCallLog).where(
                ToolCallLog.user_id == user_id,
                ToolCallLog.tool_name == tool_name,
                ToolCallLog.idempotency_key == key,
                ToolCallLog.status == "ok",
            )
        )

    def add_tool_log(self, user_id: str, tool_name: str, arguments: dict, result: dict, *,
                     status: str = "ok", error: str | None = None, latency_ms: float = 0.0,
                     idempotency_key: str = "", run_id: str = "") -> ToolCallLog:
        log = ToolCallLog(
            id=new_id("tlog"),
            run_id=run_id,
            user_id=user_id,
            tool_name=tool_name,
            arguments_json=redact_dict(arguments),
            result_json=redact_dict(result),
            status=status,
            error=error,
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
        )
        self.db.add(log)
        self.db.commit()
        return log

    def list_tool_logs(self, user_id: str, run_id: str | None = None, limit: int = 100) -> list[ToolCallLog]:
        stmt = select(ToolCallLog).where(ToolCallLog.user_id == user_id)
        if run_id:
            stmt = stmt.where(ToolCallLog.run_id == run_id)
        return list(self.db.scalars(stmt.order_by(ToolCallLog.created_at.desc()).limit(limit)))

    # ---- 审批 ----
    def create_approval(self, run_id: str, user_id: str, tool_name: str, arguments: dict) -> ApprovalRequest:
        approval = ApprovalRequest(
            id=new_id("appr"),
            run_id=run_id,
            user_id=user_id,
            tool_name=tool_name,
            arguments_json=arguments,
        )
        self.db.add(approval)
        self.db.commit()
        return approval

    def get_approval(self, user_id: str, approval_id: str) -> ApprovalRequest | None:
        return self.db.scalar(
            select(ApprovalRequest).where(ApprovalRequest.id == approval_id, ApprovalRequest.user_id == user_id)
        )

    def decide_approval(self, user_id: str, approval_id: str, decision: str, decided_by: str | None = None) -> ApprovalRequest | None:
        approval = self.get_approval(user_id, approval_id)
        if approval is None:
            return None
        if approval.status != "pending":
            raise ValueError("审批请求已处理，不能重复决策")
        approval.status = decision
        approval.decision = decision
        approval.decided_by = decided_by or user_id
        approval.decided_at = utcnow()
        self.db.commit()
        return approval

    def list_pending_approvals(self, user_id: str) -> list[ApprovalRequest]:
        return list(
            self.db.scalars(
                select(ApprovalRequest)
                .where(ApprovalRequest.user_id == user_id, ApprovalRequest.status == "pending")
                .order_by(ApprovalRequest.created_at.desc())
            )
        )

    # ---- 审计 ----
    def add_audit(self, user_id: str, action: str, resource: str = "", decision: str = "allow", details: dict | None = None) -> AuditLog:
        entry = AuditLog(
            id=new_id("aud"),
            user_id=user_id,
            action=action,
            resource=resource,
            decision=decision,
            details_json=redact_dict(details or {}),
        )
        self.db.add(entry)
        self.db.commit()
        return entry

    def list_audit(self, user_id: str, limit: int = 100) -> list[AuditLog]:
        return list(
            self.db.scalars(
                select(AuditLog).where(AuditLog.user_id == user_id).order_by(AuditLog.created_at.desc()).limit(limit)
            )
        )

    # ---- 长期记忆 ----
    def upsert_memory(self, user_id: str, kind: str, key: str, content: str, meta: dict | None = None) -> MemoryItem:
        item = self.db.scalar(
            select(MemoryItem).where(MemoryItem.user_id == user_id, MemoryItem.kind == kind, MemoryItem.key == key)
        )
        if item:
            item.content = content
            item.meta = meta or {}
            item.updated_at = utcnow()
        else:
            item = MemoryItem(id=new_id("mem"), user_id=user_id, kind=kind, key=key, content=content, meta=meta or {})
            self.db.add(item)
        self.db.commit()
        return item

    def list_memory(self, user_id: str, kind: str | None = None) -> list[MemoryItem]:
        stmt = select(MemoryItem).where(MemoryItem.user_id == user_id)
        if kind:
            stmt = stmt.where(MemoryItem.kind == kind)
        return list(self.db.scalars(stmt.order_by(MemoryItem.updated_at.desc())))

    def delete_memory(self, user_id: str, memory_id: str) -> bool:
        item = self.db.scalar(select(MemoryItem).where(MemoryItem.id == memory_id, MemoryItem.user_id == user_id))
        if item is None:
            return False
        self.db.delete(item)
        self.db.commit()
        return True

    # ---- 用户 ----
    def get_user_by_api_key(self, api_key: str) -> User | None:
        return self.db.scalar(select(User).where(User.api_key == api_key, User.is_active.is_(True)))

    def get_user(self, user_id: str) -> User | None:
        return self.db.get(User, user_id)
