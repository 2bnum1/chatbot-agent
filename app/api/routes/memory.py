"""用户记忆管理接口（严格按当前用户隔离）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.memory.manager import MemoryManager
from app.security.auth import AuthUser, get_current_user

router = APIRouter(prefix="/api/v1/memories", tags=["memory"])


class MemoryCreateRequest(BaseModel):
    kind: str = Field(default="preference", min_length=1, max_length=32)
    key: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=2000)
    meta: dict = Field(default_factory=dict)


@router.get("")
def list_memories(kind: str | None = None, user: AuthUser = Depends(get_current_user)):
    return {"user_id": user.id, "items": MemoryManager().list(user.id, kind)}


@router.post("")
def add_memory(req: MemoryCreateRequest, user: AuthUser = Depends(get_current_user)):
    return MemoryManager().add(user.id, req.kind, req.key, req.content, req.meta)


@router.get("/search")
def search_memories(q: str, top_k: int = 5, user: AuthUser = Depends(get_current_user)):
    return {"user_id": user.id, "results": MemoryManager().retrieve(user.id, q, top_k)}


@router.delete("/{memory_id}")
def delete_memory(memory_id: str, user: AuthUser = Depends(get_current_user)):
    deleted = MemoryManager().delete(user.id, memory_id)
    return {"deleted": deleted}
