"""Phase 06 MCP Server/Client 与 Agent 通过 MCP 调用业务工具测试。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.agent.graph import build_agent_graph
from app.agent.state import initial_state
from app.core.config import Settings
from app.core.errors import AppError, AuthenticationError, AuthorizationError
from app.core.ids import new_id
from app.database.base import Base
from app.database.seed import seed_mock_users
from app.llm import LLMClient
from app.main import create_app
from app.mcp.client import MCPClient, build_mcp_registry
import app.database.models  # noqa: F401


@pytest.fixture()
def mcp_env(tmp_path):
    db_path = tmp_path / "mcp.db"
    url = f"sqlite:///{db_path}"
    engine = create_engine(url, connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        seed_mock_users(db)
    return {"SQLITE_URL": url, "MOCK_STATE_PATH": str(tmp_path / "mcp_state.json")}


def test_mcp_discovery_and_tool_call(mcp_env):
    client = MCPClient("u_alice", "mock-key-u-alice", extra_env=mcp_env)
    tools = client.list_tools()
    names = {t["name"] for t in tools}
    assert {"query_order", "query_logistics", "query_refund_policy", "create_refund", "create_ticket", "update_address", "rag_search"} <= names

    resp = client.call_tool("query_order", {"order_id": "ORD-1001"})
    assert resp["ok"] and resp["data"]["order"]["item_name"] == "模拟无线耳机 Pro"


def test_mcp_auth_and_permission_and_approval(mcp_env):
    bad = MCPClient("u_alice", "wrong-key", extra_env=mcp_env)
    with pytest.raises(AppError) as exc:
        bad.list_tools()
    assert "认证" in str(exc.value)

    alice = MCPClient("u_alice", "mock-key-u-alice", extra_env=mcp_env)
    with pytest.raises(AppError) as exc:
        alice.call_tool("query_order", {"order_id": "ORD-2001"})
    assert "不属于当前用户" in str(exc.value)

    with pytest.raises(AppError) as exc:
        alice.call_tool("create_refund", {"order_id": "ORD-1001", "amount": 137.25})
    assert "审批" in str(exc.value)

    ok = alice.call_tool("create_refund", {"order_id": "ORD-1001", "amount": 137.25, "approval_decision": "approved"})
    assert ok["data"]["refund_id"].startswith("RF_")

    bob = MCPClient("u_bob", "mock-key-u-bob", extra_env=mcp_env)
    with pytest.raises(AppError) as exc:
        bob.call_tool("create_refund", {"order_id": "ORD-2001", "amount": 10, "approval_decision": "approved"})
    assert "无权" in str(exc.value)


def test_agent_calls_mcp_server_tools(mcp_env):
    registry = build_mcp_registry("u_alice", "mock-key-u-alice", extra_env=mcp_env)
    assert len(registry.list_tools()) == 7
    settings = Settings(LLM_PROVIDER="mock", CHECKPOINT_BACKEND="sqlite")
    graph = build_agent_graph(LLMClient(settings), registry=registry, settings=settings)
    session = new_id("sess_mcp")
    result = graph.invoke(
        initial_state(session, "u_alice", "查询订单 ORD-1001", trace_id="tr_mcp"),
        config={"configurable": {"thread_id": f"u_alice:{session}"}, "recursion_limit": 20},
    )
    assert result["status"] == "completed"
    assert "模拟无线耳机 Pro" in result["final_answer"]
    assert "tool:query_order" in result["steps"]


def test_mcp_api_routes(mcp_env, monkeypatch):
    # 让 API 进程内的 MCPClient 子进程使用隔离 DB
    orig_params = MCPClient._server_params

    def patched_params(self):
        params = orig_params(self)
        params.env.update(mcp_env)
        return params

    monkeypatch.setattr(MCPClient, "_server_params", patched_params)
    client = TestClient(create_app())
    tools = client.get("/api/v1/mcp/tools", headers={"X-User-Id": "u_alice"}).json()
    assert len(tools["tools"]) == 7
    resp = client.post("/api/v1/mcp/call", json={"tool": "query_order", "arguments": {"order_id": "ORD-1001"}}, headers={"X-User-Id": "u_alice"})
    assert resp.status_code == 200
    assert resp.json()["data"]["order"]["order_id"] == "ORD-1001"
