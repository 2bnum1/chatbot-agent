"""会话、任务记录、日志与审计查询接口（严格按当前用户隔离）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.database.repository import Repository
from app.database.session import get_db
from app.security.auth import AuthUser, get_current_user

router = APIRouter(prefix="/api/v1", tags=["sessions"])


class ConversationItem(BaseModel):
    id: str
    title: str
    status: str
    created_at: str
    updated_at: str


class MessageItem(BaseModel):
    id: str
    role: str
    content: str
    created_at: str


class TaskRunItem(BaseModel):
    id: str
    session_id: str
    status: str
    intent: str
    final_answer: str
    usage_json: dict
    created_at: str


@router.get("/conversations", response_model=list[ConversationItem])
def list_conversations(db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    return [
        ConversationItem(id=c.id, title=c.title, status=c.status, created_at=str(c.created_at), updated_at=str(c.updated_at))
        for c in Repository(db).list_conversations(user.id)
    ]


@router.get("/conversations/{session_id}/messages", response_model=list[MessageItem])
def get_messages(session_id: str, db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    repo = Repository(db)
    if repo.get_conversation(user.id, session_id) is None:
        raise NotFoundError("会话不存在或无权限访问")
    return [
        MessageItem(id=m.id, role=m.role, content=m.content, created_at=str(m.created_at))
        for m in repo.list_messages(user.id, session_id)
    ]


@router.get("/task-runs", response_model=list[TaskRunItem])
def list_task_runs(session_id: str | None = None, db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    return [
        TaskRunItem(
            id=r.id,
            session_id=r.session_id,
            status=r.status,
            intent=r.intent,
            final_answer=r.final_answer,
            usage_json=r.usage_json or {},
            created_at=str(r.created_at),
        )
        for r in Repository(db).list_task_runs(user.id, session_id)
    ]


@router.get("/task-runs/{run_id}", response_model=TaskRunItem)
def get_task_run(run_id: str, db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    run = Repository(db).get_task_run(user.id, run_id)
    if run is None:
        raise NotFoundError("任务记录不存在或无权限访问")
    return TaskRunItem(
        id=run.id,
        session_id=run.session_id,
        status=run.status,
        intent=run.intent,
        final_answer=run.final_answer,
        usage_json=run.usage_json or {},
        created_at=str(run.created_at),
    )


@router.get("/audit-logs")
def list_audit_logs(db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    return [
        {"id": a.id, "action": a.action, "resource": a.resource, "decision": a.decision, "details": a.details_json, "created_at": str(a.created_at)}
        for a in Repository(db).list_audit(user.id)
    ]


@router.get("/tool-logs")
def list_tool_logs(db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    return [
        {"id": t.id, "tool_name": t.tool_name, "arguments": t.arguments_json, "result": t.result_json, "status": t.status, "latency_ms": t.latency_ms, "created_at": str(t.created_at)}
        for t in Repository(db).list_tool_logs(user.id)
    ]
