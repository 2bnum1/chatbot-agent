"""全局测试隔离：每个测试使用独立内存数据库、检查点、缓存与模拟业务状态。"""
from __future__ import annotations

import os
import sys
import types

# 自动化测试默认强制确定性 Mock 模型，避免消耗真实 API 凭证；
# 真实模型联调请用 scripts/verify_live_llm.py 或 EAP_TEST_REAL_LLM=1。
os.environ["LLM_PROVIDER"] = "mock"
os.environ["LLM_API_KEY"] = ""

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.database.base import Base
import app.database.models  # noqa: F401


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    from app.core.config import get_settings
    get_settings.cache_clear()
    import app.agent.checkpoint as ckpt_mod
    import app.api.deps as deps_mod
    import app.database.session as db_session
    import app.rag.pipeline as rag_mod
    import app.tools.business as business_mod
    import app.tools.mock_data as mock_data_mod
    from app.database.seed import seed_mock_users

    orig_engine = db_session.get_engine
    orig_factory = db_session.get_session_factory
    orig_checkpointer = ckpt_mod.get_checkpointer
    for fn in (orig_engine, orig_factory, deps_mod.get_llm_client, deps_mod.get_graph, rag_mod.get_rag_pipeline, orig_checkpointer):
        if hasattr(fn, "cache_clear"):
            fn.cache_clear()

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        seed_mock_users(db)

    monkeypatch.setattr(db_session, "get_engine", lambda: engine)
    monkeypatch.setattr(db_session, "get_session_factory", lambda: factory)
    monkeypatch.setattr(ckpt_mod, "get_checkpointer", lambda: InMemorySaver())
    monkeypatch.setattr(mock_data_mod, "STATE_PATH", tmp_path / "mock_state.json")
    mock_db = mock_data_mod.MockBusinessDB(state_path=tmp_path / "mock_state.json")
    monkeypatch.setattr(mock_data_mod, "_MOCK_DB", mock_db)
    monkeypatch.setattr(business_mod, "get_mock_db", lambda: mock_db)

    for mod in list(sys.modules.values()):
        if not isinstance(mod, types.ModuleType) or not mod.__name__.startswith("app."):
            continue
        if getattr(mod, "get_engine", None) is orig_engine:
            monkeypatch.setattr(mod, "get_engine", lambda: engine, raising=False)
        if getattr(mod, "get_session_factory", None) is orig_factory:
            monkeypatch.setattr(mod, "get_session_factory", lambda: factory, raising=False)
        if getattr(mod, "get_checkpointer", None) is orig_checkpointer:
            monkeypatch.setattr(mod, "get_checkpointer", lambda: InMemorySaver(), raising=False)
    yield
