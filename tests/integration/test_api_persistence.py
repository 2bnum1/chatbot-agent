"""Phase 02 会话持久化与用户隔离集成测试。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture()
def client():
    return TestClient(create_app())


def test_chat_persists_conversation_and_task_run(client):
    from app.core.ids import new_id

    sid = new_id("sess_persist")
    resp = client.post("/api/v1/chat", json={"message": "查询退款政策", "session_id": sid}, headers={"X-User-Id": "u_alice"})
    assert resp.status_code == 200
    assert resp.json()["run_id"].startswith("run_")
    convs = client.get("/api/v1/conversations", headers={"X-User-Id": "u_alice"}).json()
    assert any(c["id"] == sid for c in convs)
    msgs = client.get(f"/api/v1/conversations/{sid}/messages", headers={"X-User-Id": "u_alice"}).json()
    assert len(msgs) == 2
    assert msgs[0]["content"] == "查询退款政策"
    runs = client.get("/api/v1/task-runs", headers={"X-User-Id": "u_alice"}).json()
    assert any(r["id"] == resp.json()["run_id"] for r in runs)
    assert client.get("/api/v1/audit-logs", headers={"X-User-Id": "u_alice"}).json()


def test_users_cannot_read_each_others_sessions(client):
    from app.core.ids import new_id

    sid = new_id("sess_private")
    client.post("/api/v1/chat", json={"message": "Alice 私有消息", "session_id": sid}, headers={"X-User-Id": "u_alice"})
    assert client.get(f"/api/v1/conversations/{sid}/messages", headers={"X-User-Id": "u_bob"}).status_code == 404
    assert sid not in [c["id"] for c in client.get("/api/v1/conversations", headers={"X-User-Id": "u_bob"}).json()]
    assert client.get(f"/api/v1/task-runs/{sid}", headers={"X-User-Id": "u_bob"}).status_code == 404


def test_api_auth_enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "API_AUTH_ENABLED", True)
    client = TestClient(create_app())
    assert client.get("/api/v1/conversations").status_code == 401
    assert client.get("/api/v1/conversations", headers={"X-API-Key": "mock-key-u-bob"}).status_code == 200
    assert client.get("/api/v1/conversations", headers={"X-API-Key": "bad-key"}).status_code == 401
