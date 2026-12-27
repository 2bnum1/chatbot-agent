"""LangGraph Checkpoint 持久化：PostgreSQL / SQLite / 内存。"""
from __future__ import annotations

import os
import sqlite3
from functools import lru_cache

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def get_checkpointer() -> BaseCheckpointSaver:
    settings = get_settings()
    backend = settings.CHECKPOINT_BACKEND
    if backend == "postgres":
        try:
            from langgraph.checkpoint.postgres import PostgresSaver

            cm = PostgresSaver.from_conn_string(settings.DATABASE_URL)
            saver = cm.__enter__()
            saver.setup()
            logger.info("checkpoint.connected", backend="postgres")
            return saver
        except Exception as exc:  # noqa: BLE001
            if settings.is_production:
                raise
            logger.warning("checkpoint.fallback", reason=str(exc)[:200])
    if backend in ("sqlite", "postgres"):
        path = settings.SQLITE_URL.replace("sqlite:///", "", 1)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        saver = SqliteSaver(conn)
        logger.info("checkpoint.connected", backend="sqlite", path=path)
        return saver
    logger.info("checkpoint.connected", backend="memory")
    return InMemorySaver()
