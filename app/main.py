"""FastAPI 应用入口。"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.routes import approvals, chat, health, mcp, memory, metrics, rag, sessions, tools
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.database.seed import seed_mock_users
from app.database.session import get_session_factory, init_db

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)
    logger.info("app.startup", env=settings.ENV, llm_provider=settings.LLM_PROVIDER, model=settings.LLM_MODEL)
    yield
    logger.info("app.shutdown")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Enterprise-Agent-Platform",
        version=__version__,
        description="企业级智能业务 Agent 平台（模拟售后客服业务，全部使用 Mock 数据）",
        lifespan=lifespan,
    )
    init_db()
    with get_session_factory()() as db:
        seed_mock_users(db)
    app.add_exception_handler(AppError, _handle_app_error)
    app.include_router(health.router)
    app.include_router(chat.router)
    app.include_router(sessions.router)
    app.include_router(rag.router)
    app.include_router(tools.router)
    app.include_router(mcp.router)
    app.include_router(memory.router)
    app.include_router(approvals.router)
    app.include_router(metrics.router)
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    if frontend.is_dir():
        app.mount("/static", StaticFiles(directory=str(frontend)), name="static")

        @app.get("/", include_in_schema=False)
        def demo_ui():
            return FileResponse(str(frontend / "index.html"))
    return app


async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
    logger.warning("app.error", code=exc.code, message=exc.message, details=exc.details)
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


app = create_app()
