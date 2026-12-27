"""ID 与幂等键工具。"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex
    return f"{prefix}_{raw}" if prefix else raw


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def idempotency_key(user_id: str, tool_name: str, arguments: dict) -> str:
    """基于用户、工具与规范化参数生成稳定幂等键。"""
    import json

    canonical = json.dumps({"user_id": user_id, "tool": tool_name, "args": arguments}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
