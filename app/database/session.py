"""数据库引擎与会话管理。

优先 PostgreSQL；本地无 PG 服务时（非生产环境且 DB_FALLBACK_TO_SQLITE=true）
降级到 SQLite 以便完整跑通测试与演示，生产环境不允许降级。
"""
from __future__ import annotations

import os
from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.database.base import Base
import app.database.models  # noqa: F401 确保模型注册


def _resolve_database_url(settings: Settings) -> str:
    if settings.is_production:
        return settings.DATABASE_URL
    if settings.DB_FALLBACK_TO_SQLITE:
        return settings.SQLITE_URL
    return settings.DATABASE_URL


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    settings = get_settings()
    url = _resolve_database_url(settings)
    if url.startswith("sqlite"):
        path = url.replace("sqlite:///", "", 1)
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False}, future=True)
    return create_engine(url, pool_pre_ping=True, future=True)


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False, class_=Session)


def init_db() -> None:
    Base.metadata.create_all(bind=get_engine())


def check_db_health() -> dict:
    engine = get_engine()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "dialect": engine.dialect.name}


def get_db() -> Generator[Session, None, None]:
    db = get_session_factory()()
    try:
        yield db
    except AppError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
