"""健康检查与运行信息。"""
from __future__ import annotations

from fastapi import APIRouter

from app import __version__
from app.api.deps import get_llm_client
from app.core.cache import get_cache
from app.core.config import get_settings
from app.database.session import check_db_health

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "enterprise-agent-platform", "version": __version__}


@router.get("/ready")
def ready() -> dict:
    settings = get_settings()
    return {
        "status": "ready",
        "llm_provider": settings.LLM_PROVIDER,
        "llm_model": settings.LLM_MODEL,
        "mock_mode": settings.is_mock_llm,
    }


@router.get("/info")
def info() -> dict:
    settings = get_settings()
    return {
        "version": __version__,
        "env": settings.ENV,
        "provider": get_llm_client().provider_name,
        "model": settings.LLM_MODEL,
        "db": check_db_health(),
        "cache": type(get_cache()).__name__,
        "note": "所有业务数据均为模拟数据，禁止连接真实企业系统",
    }
