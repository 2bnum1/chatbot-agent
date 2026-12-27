"""对话接口：LangGraph Agent 执行 + 任务记录持久化。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_graph
from app.agent.graph import thread_id
from app.agent.state import initial_state
from app.core.config import get_settings
from app.core.ids import new_id
from app.observability.metrics import AGENT_LATENCY, AGENT_RUNS, LLM_TOKENS
from app.observability.tracing import span
from app.database.repository import Repository
from app.database.session import get_db
from app.security.auth import AuthUser, get_current_user

router = APIRouter(prefix="/api/v1", tags=["chat"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(default_factory=lambda: new_id("sess"))
    user_id: str | None = None  # 兼容旧客户端；实际身份始终以认证用户为准


class ChatResponse(BaseModel):
    session_id: str
    run_id: str
    answer: str
    status: str
    intent: str
    steps: list[str]
    citations: list[dict]
    pending_approval: dict | None
    usage: dict[str, int]


@router.post("/chat", response_model=ChatResponse)
def chat(
    req: ChatRequest,
    db: Session = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
) -> ChatResponse:
    repo = Repository(db)
    trace_id = new_id("tr")
    run = repo.create_task_run(user.id, req.session_id, trace_id)
    repo.add_message(user.id, req.session_id, "user", req.message)

    state = initial_state(req.session_id, user.id, req.message, trace_id=trace_id)
    state.setdefault("metadata", {})["run_id"] = run.id
    with span("api.chat", {"user_id": user.id, "session_id": req.session_id, "trace_id": trace_id}), AGENT_LATENCY.labels("pending").time():
        result = get_graph().invoke(
            state,
            config={"configurable": {"thread_id": thread_id(user.id, req.session_id)}, "recursion_limit": get_settings().AGENT_RECURSION_LIMIT},
        )
    answer = result.get("final_answer", "")
    usage = result.get("usage", {})
    status = result.get("status", "completed")
    AGENT_RUNS.labels(status=status, intent=result.get("intent", "")).inc()
    LLM_TOKENS.labels(provider=get_settings().LLM_PROVIDER).inc(usage.get("total_tokens", 0))

    repo.add_message(user.id, req.session_id, "assistant", answer)
    repo.update_task_run(
        run.id,
        user.id,
        status=status,
        intent=result.get("intent", ""),
        final_answer=answer,
        usage_json=usage,
        plan_json={"steps": result.get("steps", []), "plan": result.get("plan", []), "pending_approval": result.get("pending_approval")},
    )
    repo.add_audit(user.id, "chat", resource=req.session_id, details={"run_id": run.id, "trace_id": trace_id, "intent": result.get("intent", "")})
    return ChatResponse(
        session_id=req.session_id,
        run_id=run.id,
        answer=answer,
        status=status,
        intent=result.get("intent", ""),
        steps=result.get("steps", []),
        citations=result.get("citations", []),
        pending_approval=result.get("pending_approval"),
        usage=usage,
    )
