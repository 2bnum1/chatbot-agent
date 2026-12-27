"""Redis 缓存抽象与本地内存降级实现（接口一致）。"""
from __future__ import annotations

import json
import time
from functools import lru_cache
from typing import Any, Protocol

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class CacheBackend(Protocol):
    def get(self, key: str) -> Any | None: ...
    def set(self, key: str, value: Any, ttl: int | None = None) -> bool: ...
    def delete(self, key: str) -> bool: ...
    def exists(self, key: str) -> bool: ...


class InMemoryCache:
    """测试/本地无 Redis 时的降级缓存，支持 TTL 与用户命名空间隔离。"""

    def __init__(self):
        self._store: dict[str, tuple[Any, float | None]] = {}

    def get(self, key: str) -> Any | None:
        item = self._store.get(key)
        if item is None:
            return None
        value, expires = item
        if expires is not None and time.time() > expires:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        self._store[key] = (value, time.time() + ttl if ttl else None)
        return True

    def delete(self, key: str) -> bool:
        return self._store.pop(key, None) is not None

    def exists(self, key: str) -> bool:
        return self.get(key) is not None


class RedisCache:
    def __init__(self, url: str):
        import redis

        self.client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1, socket_timeout=2)
        self.client.ping()

    def get(self, key: str) -> Any | None:
        raw = self.client.get(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return raw

    def set(self, key: str, value: Any, ttl: int | None = None) -> bool:
        raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        return bool(self.client.set(key, raw, ex=ttl))

    def delete(self, key: str) -> bool:
        return bool(self.client.delete(key))

    def exists(self, key: str) -> bool:
        return bool(self.client.exists(key))


@lru_cache(maxsize=1)
def get_cache() -> CacheBackend:
    settings = get_settings()
    try:
        cache = RedisCache(settings.REDIS_URL)
        logger.info("cache.connected", backend="redis")
        return cache
    except Exception as exc:  # noqa: BLE001
        if settings.is_production:
            raise
        logger.warning("cache.fallback", backend="in_memory", reason=str(exc)[:200])
        return InMemoryCache()


def scoped_key(user_id: str, namespace: str, key: str) -> str:
    """强制用户前缀，防止跨用户缓存串数据。"""
    return f"eap:{user_id}:{namespace}:{key}"
