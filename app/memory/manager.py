"""Memory 管理：会话短期记忆、用户长期记忆、上下文压缩与用户隔离。"""
from __future__ import annotations

from typing import Any

from app.core.cache import CacheBackend, get_cache, scoped_key
from app.core.logging import get_logger
from app.database.repository import Repository
from app.database.session import get_session_factory
from app.rag.tokenizer import tokenize

logger = get_logger(__name__)


class MemoryManager:
    def __init__(self, cache: CacheBackend | None = None):
        self.cache = cache

    def _cache(self) -> CacheBackend:
        return self.cache or get_cache()

    def add(self, user_id: str, kind: str, key: str, content: str, meta: dict | None = None) -> dict[str, Any]:
        with get_session_factory()() as db:
            repo = Repository(db)
            item = repo.upsert_memory(user_id, kind, key, content, meta)
            repo.add_audit(user_id, "memory_upsert", resource=kind, details={"key": key, "content": content})
            return {"id": item.id, "kind": item.kind, "key": item.key, "content": item.content}

    def list(self, user_id: str, kind: str | None = None) -> list[dict[str, Any]]:
        with get_session_factory()() as db:
            return [
                {"id": m.id, "kind": m.kind, "key": m.key, "content": m.content, "meta": m.meta}
                for m in Repository(db).list_memory(user_id, kind)
            ]

    def delete(self, user_id: str, memory_id: str) -> bool:
        with get_session_factory()() as db:
            repo = Repository(db)
            deleted = repo.delete_memory(user_id, memory_id)
            if deleted:
                repo.add_audit(user_id, "memory_delete", resource=memory_id)
            return deleted

    def retrieve(self, user_id: str, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        items = self.list(user_id)
        q = set(tokenize(query))
        scored = []
        for item in items:
            tokens = set(tokenize(item["content"] + " " + item["key"]))
            score = len(q & tokens) / max(1, len(q))
            if score > 0:
                scored.append({**item, "score": round(score, 4)})
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:top_k]

    @staticmethod
    def compress_history(history: list[str], *, max_chars: int = 1200, recent_turns: int = 3) -> str:
        """确定性上下文压缩：保留最近若干轮，旧轮次摘要化（可复现）。"""
        if not history:
            return ""
        recent = history[-recent_turns:]
        older = history[:-recent_turns]
        parts: list[str] = []
        if older:
            condensed = "；".join(f"{t[:60]}…" if len(t) > 60 else t for t in older[-6:])
            parts.append(f"[历史摘要] {condensed[:max_chars // 2]}")
        parts.extend(f"用户/助手：{t[:300]}" for t in recent)
        return "\n".join(parts)[:max_chars]

    def short_term_summary(self, user_id: str, session_id: str) -> str:
        return str(self._cache().get(scoped_key(user_id, "short_term", session_id)) or "")

    def update_short_term(self, user_id: str, session_id: str, user_text: str, assistant_text: str, *, max_chars: int = 1200) -> str:
        key = scoped_key(user_id, "short_term", session_id)
        prev = self.short_term_summary(user_id, session_id)
        combined = [p for p in prev.split("\n") if p]
        combined.extend([f"用户：{user_text[:300]}", f"助手：{assistant_text[:300]}"])
        summary = self.compress_history(combined, max_chars=max_chars, recent_turns=4)
        self._cache().set(key, summary, ttl=86400)
        return summary

    def build_context(self, user_id: str, session_id: str, history: list[str], query: str = "") -> str:
        """构建严格用户隔离的短期+长期记忆上下文。"""
        parts: list[str] = []
        short = self.short_term_summary(user_id, session_id)
        if short:
            parts.append(f"[短期记忆] {short}")
        elif history:
            parts.append(f"[会话历史压缩] {self.compress_history(history)}")
        if query:
            long_term = self.retrieve(user_id, query, top_k=3)
            if long_term:
                parts.append("[长期记忆] " + "；".join(f"{m['key']}: {m['content']}" for m in long_term))
        return "\n".join(parts)
