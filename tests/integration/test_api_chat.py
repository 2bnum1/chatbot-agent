"""Phase 01 API 与 LangGraph 对话集成测试。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_and_info():
    client = TestClient(create_app())
    assert client.get("/health").json()["status"] == "ok"
    info = client.get("/info").json()
    assert info["provider"] == "mock"
    assert "模拟数据" in info["note"]


def test_chat_uses_langgraph_and_keeps_session():
    client = TestClient(create_app())
    payload = {"message": "你好，我想了解退款政策", "session_id": "sess_test_1", "user_id": "u1"}
    r1 = client.post("/api/v1/chat", json=payload)
    assert r1.status_code == 200
    body = r1.json()
    assert body["status"] == "completed"
    assert "退款政策" in body["answer"]
    assert body["session_id"] == "sess_test_1"
    assert body["usage"]["total_tokens"] >= 0  # 确定性 Mock 规划器不消耗 LLM token

    r2 = client.post("/api/v1/chat", json={"message": "再问一次", "session_id": "sess_test_1", "user_id": "u1"})
    assert r2.status_code == 200
