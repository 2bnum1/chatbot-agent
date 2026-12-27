"""工具注册表治理能力测试：Schema、权限、幂等、超时、重试、审批、日志。"""
from __future__ import annotations

import time
from typing import Any

import pytest

from app.core.errors import ApprovalRequired, AuthorizationError, ValidationError
from app.database.base import Base
from app.database.repository import Repository
from app.database.seed import seed_mock_users
from app.database.session import get_engine, get_session_factory
from app.tools.base import Tool, ToolContext, ToolSpec
from app.tools.registry import ToolRegistry
import app.database.models  # noqa: F401


class FlakyTool(Tool):
    spec = ToolSpec(
        name="flaky_tool",
        description="模拟偶发失败工具",
        parameters={"type": "object", "properties": {"value": {"type": "integer"}}, "required": ["value"]},
        required_permission="order:read",
        max_retries=2,
    )

    def __init__(self):
        self.calls = 0

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        self.calls += 1
        if self.calls < 2:
            raise RuntimeError("模拟临时故障")
        return {"mock_data": True, "value": arguments["value"]}


class SlowTool(Tool):
    spec = ToolSpec(
        name="slow_tool",
        description="模拟超时工具",
        parameters={"type": "object", "properties": {}},
        required_permission="order:read",
        timeout_seconds=0.05,
        max_retries=0,
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        time.sleep(0.3)
        return {"mock_data": True}


class SensitiveTool(Tool):
    spec = ToolSpec(
        name="sensitive_tool",
        description="模拟敏感写操作",
        parameters={"type": "object", "properties": {"amount": {"type": "number"}}, "required": ["amount"]},
        required_permission="refund:create",
        sensitive=True,
    )

    def __init__(self):
        self.calls = 0

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        self.calls += 1
        return {"mock_data": True, "amount": arguments["amount"], "executions": self.calls}


@pytest.fixture()
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        seed_mock_users(session)
        yield session


def test_schema_validation_and_permission(db):
    registry = ToolRegistry(db)
    registry.register(FlakyTool())
    ctx = ToolContext(user_id="u_alice")
    with pytest.raises(ValidationError):
        registry.dispatch("flaky_tool", {"value": "not_int"}, ctx)
    with pytest.raises(ValidationError):
        registry.dispatch("unknown_tool", {}, ctx)
    # u_bob 有 order:read 权限，用一个不存在的权限工具验证拒绝
    restricted = ToolRegistry(db)
    class AdminTool(Tool):
        spec = ToolSpec(name="admin_tool", description="", parameters={"type": "object", "properties": {}}, required_permission="approval:decide")
        def execute(self, arguments, context):
            return {"mock_data": True}
    restricted.register(AdminTool())
    with pytest.raises(AuthorizationError):
        restricted.dispatch("admin_tool", {}, ToolContext(user_id="u_alice"))
    assert restricted.dispatch("admin_tool", {}, ToolContext(user_id="u_admin")).ok


def test_retry_and_idempotency(db):
    tool = FlakyTool()
    registry = ToolRegistry(db)
    registry.register(tool)
    ctx = ToolContext(user_id="u_alice", run_id="run_x")
    r1 = registry.dispatch("flaky_tool", {"value": 7}, ctx)
    assert r1.ok and tool.calls == 2  # 第一次失败，受控重试后成功
    r2 = registry.dispatch("flaky_tool", {"value": 7}, ctx)
    assert r2.ok and r2.idempotent_replay and tool.calls == 2  # 幂等重放不重复执行
    logs = Repository(db).list_tool_logs("u_alice", "run_x")
    assert len(logs) == 2  # 一次失败 + 一次成功，重放不新增业务日志


def test_timeout(db):
    registry = ToolRegistry(db)
    registry.register(SlowTool())
    with pytest.raises(Exception) as exc:
        registry.dispatch("slow_tool", {}, ToolContext(user_id="u_alice"))
    assert "超时" in str(exc.value)


def test_sensitive_approval_required_and_no_duplicate(db):
    tool = SensitiveTool()
    registry = ToolRegistry(db)
    registry.register(tool)
    ctx = ToolContext(user_id="u_alice")
    with pytest.raises(ApprovalRequired):
        registry.dispatch("sensitive_tool", {"amount": 100}, ctx)
    assert tool.calls == 0
    approved = ToolContext(user_id="u_alice", approval_decision="approved")
    r1 = registry.dispatch("sensitive_tool", {"amount": 100}, approved)
    assert r1.ok and tool.calls == 1
    r2 = registry.dispatch("sensitive_tool", {"amount": 100}, approved)
    assert r2.ok and r2.idempotent_replay and tool.calls == 1
