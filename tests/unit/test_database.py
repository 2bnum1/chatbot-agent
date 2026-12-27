"""Phase 02 数据库、缓存与检查点测试。"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent.checkpoint import get_checkpointer
from app.core.cache import InMemoryCache, scoped_key
from app.database.base import Base
from app.database.repository import Repository
from app.database.seed import seed_mock_users
import app.database.models  # noqa: F401


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        seed_mock_users(session)
        yield session


def test_seed_users_and_isolation(db):
    repo = Repository(db)
    assert repo.get_user("u_demo") is not None
    assert repo.get_user_by_api_key("mock-key-u-alice").id == "u_alice"
    assert repo.get_user_by_api_key("invalid") is None

    repo.create_conversation("u_alice", "sess_a")
    repo.add_message("u_alice", "sess_a", "user", "Alice 的订单")
    repo.create_conversation("u_bob", "sess_b")

    assert len(repo.list_messages("u_alice", "sess_a")) == 1
    assert repo.list_messages("u_bob", "sess_a") == []
    assert repo.get_conversation("u_bob", "sess_a") is None
    assert repo.get_conversation("u_alice", "sess_b") is None


def test_task_run_tool_log_approval_audit_memory(db):
    repo = Repository(db)
    run = repo.create_task_run("u_alice", "sess_a", "tr_1")
    assert repo.update_task_run(run.id, "u_bob", status="hacked") is None
    assert repo.update_task_run(run.id, "u_alice", status="completed", intent="refund").status == "completed"
    assert repo.get_task_run("u_bob", run.id) is None

    log = repo.add_tool_log("u_alice", "create_refund", {"order_id": "O1"}, {"ok": True}, idempotency_key="k1")
    assert repo.get_tool_log_by_idempotency_key("u_alice", "create_refund", "k1").id == log.id
    assert repo.get_tool_log_by_idempotency_key("u_bob", "create_refund", "k1") is None

    approval = repo.create_approval(run.id, "u_alice", "create_refund", {"order_id": "O1"})
    assert repo.decide_approval("u_alice", approval.id, "approved").status == "approved"
    with pytest.raises(ValueError):
        repo.decide_approval("u_alice", approval.id, "rejected")
    assert repo.decide_approval("u_bob", approval.id, "rejected") is None

    repo.add_audit("u_alice", "tool_call", resource="create_refund")
    assert len(repo.list_audit("u_alice")) == 1
    assert len(repo.list_audit("u_bob")) == 0

    repo.upsert_memory("u_alice", "preference", "lang", "中文")
    repo.upsert_memory("u_alice", "preference", "lang", "English")
    assert len(repo.list_memory("u_alice")) == 1
    assert repo.list_memory("u_alice")[0].content == "English"
    assert repo.list_memory("u_bob") == []
    mem_id = repo.list_memory("u_alice")[0].id
    assert repo.delete_memory("u_bob", mem_id) is False
    assert repo.delete_memory("u_alice", mem_id) is True


def test_cache_ttl_and_user_scope():
    cache = InMemoryCache()
    key = scoped_key("u_alice", "summary", "sess_1")
    cache.set(key, {"v": 1}, ttl=1)
    assert cache.get(key) == {"v": 1}
    assert cache.get(scoped_key("u_bob", "summary", "sess_1")) is None
    assert cache.exists(key)
    cache.delete(key)
    assert cache.get(key) is None


def test_checkpoint_persistence():
    saver = get_checkpointer()
    assert saver is not None
    assert hasattr(saver, "get_tuple")
