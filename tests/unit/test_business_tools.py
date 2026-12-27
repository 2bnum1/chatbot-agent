"""Phase 05 六个 Mock 业务工具单元测试。"""
from __future__ import annotations

import pytest

from app.core.errors import ApprovalRequired, NotFoundError, ValidationError
from app.database.base import Base
from app.database.repository import Repository
from app.database.seed import seed_mock_users
from app.database.session import get_engine, get_session_factory
from app.tools.base import ToolContext
from app.tools.business import (
    CreateRefundTool,
    CreateTicketTool,
    QueryLogisticsTool,
    QueryOrderTool,
    QueryRefundPolicyTool,
    UpdateAddressTool,
)
from app.tools.mock_data import MockBusinessDB
from app.tools.registry import ToolRegistry
import app.database.models  # noqa: F401


@pytest.fixture()
def env(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        seed_mock_users(db)
        registry = ToolRegistry(db)
        for cls in (QueryOrderTool, QueryLogisticsTool, QueryRefundPolicyTool, CreateRefundTool, CreateTicketTool, UpdateAddressTool):
            registry.register(cls())
    mock_db = MockBusinessDB(state_path=tmp_path / "mock_state.json")
    monkeypatch.setattr("app.tools.business.get_mock_db", lambda: mock_db)
    return registry, mock_db


def test_query_order_and_ownership(env):
    registry, _ = env
    r = registry.dispatch("query_order", {"order_id": "ORD-1001"}, ToolContext(user_id="u_alice"))
    assert r.ok and r.data["order"]["item_name"] == "模拟无线耳机 Pro"
    assert r.data["mock_data"] is True
    with pytest.raises(NotFoundError):
        registry.dispatch("query_order", {"order_id": "ORD-1001"}, ToolContext(user_id="u_bob"))
    with pytest.raises(ValidationError):
        registry.dispatch("query_order", {"order_id": "bad id!"}, ToolContext(user_id="u_alice"))


def test_query_logistics(env):
    registry, _ = env
    r = registry.dispatch("query_logistics", {"order_id": "ORD-1002"}, ToolContext(user_id="u_alice"))
    assert r.ok and "MOCK-JD-1002" == r.data["logistics"]["tracking_no"]
    with pytest.raises(NotFoundError):
        registry.dispatch("query_logistics", {"order_id": "ORD-1002"}, ToolContext(user_id="u_bob"))


def test_query_refund_policy_returns_citations(env):
    registry, _ = env
    r = registry.dispatch("query_refund_policy", {"query": "七天无理由退款条件"}, ToolContext(user_id="u_alice"))
    assert r.ok and r.data["citations"]
    assert "退款" in r.data["documents"][0]["text"]


def test_create_refund_requires_approval_and_validates(env):
    registry, _ = env
    ctx = ToolContext(user_id="u_alice")
    with pytest.raises(ApprovalRequired):
        registry.dispatch("create_refund", {"order_id": "ORD-1001", "amount": 200}, ctx)
    # 未审批前不得产生业务写操作
    approved = ToolContext(user_id="u_alice", approval_decision="approved")
    r = registry.dispatch("create_refund", {"order_id": "ORD-1001", "amount": 200}, approved)
    assert r.ok and r.data["refund_id"].startswith("RF_")
    assert r.data["requires_supervisor_approval"] is False
    # 幂等重放
    r2 = registry.dispatch("create_refund", {"order_id": "ORD-1001", "amount": 200}, approved)
    assert r2.idempotent_replay and r2.data["refund_id"] == r.data["refund_id"]
    # 超额退款被拒绝
    with pytest.raises(ValidationError):
        registry.dispatch("create_refund", {"order_id": "ORD-1001", "amount": 9999}, approved)
    # 超过 15 天的订单不可退款
    with pytest.raises(ValidationError):
        registry.dispatch("create_refund", {"order_id": "ORD-1003", "amount": 100}, approved)


def test_create_ticket_and_permission(env):
    registry, _ = env
    ctx = ToolContext(user_id="u_alice")
    r = registry.dispatch("create_ticket", {"issue": "物流异常申诉", "order_id": "ORD-1001"}, ctx)
    assert r.ok and r.data["ticket_id"].startswith("TK_")
    with pytest.raises(NotFoundError):
        registry.dispatch("create_ticket", {"issue": "越权工单", "order_id": "ORD-2001"}, ctx)
    # u_bob 没有 refund:create 权限
    with pytest.raises(Exception) as exc:
        registry.dispatch("create_refund", {"order_id": "ORD-2001", "amount": 10}, ToolContext(user_id="u_bob", approval_decision="approved"))
    assert "无权" in str(exc.value)


def test_update_address_sensitive_and_shipping_state(env):
    registry, _ = env
    ctx = ToolContext(user_id="u_demo", approval_decision="approved")
    r = registry.dispatch("update_address", {"order_id": "ORD-3001", "new_address": "模拟市 D 区 99 号"}, ctx)
    assert r.ok and r.data["new_address"] == "模拟市 D 区 99 号"
    # 已发货订单不可改地址（ORD-3002 属于 u_demo 且已发货）
    with pytest.raises(ValidationError):
        registry.dispatch("update_address", {"order_id": "ORD-3002", "new_address": "模拟市 E 区 88 号"}, ctx)
    # 越权订单被归属检查拦截
    with pytest.raises(NotFoundError):
        registry.dispatch("update_address", {"order_id": "ORD-1001", "new_address": "模拟市 E 区 88 号"}, ctx)
    # 无审批拒绝
    with pytest.raises(ApprovalRequired):
        registry.dispatch("update_address", {"order_id": "ORD-3001", "new_address": "模拟市 D 区 100 号"}, ToolContext(user_id="u_demo"))
