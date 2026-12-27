"""模型统一适配层单元测试。"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.core.config import Settings
from app.llm import LLMMessage, LLMRequest, OpenAICompatibleProvider, build_provider
from app.llm.adapter import _normalize_content, _normalize_tool_calls, _normalize_usage
from app.llm.providers import get_profile


def test_provider_switch_by_config():
    mock = build_provider(Settings(LLM_PROVIDER="mock"))
    assert mock.name == "mock"
    assert build_provider(Settings(LLM_PROVIDER="deepseek", LLM_API_KEY="k")).name == "deepseek"
    assert build_provider(Settings(LLM_PROVIDER="custom", LLM_API_KEY="k", LLM_BASE_URL="http://localhost:9000/v1")).name == "custom"
    # 无 API Key 时自动降级 mock，不写死供应商
    assert build_provider(Settings(LLM_PROVIDER="openai", LLM_API_KEY="")).name == "mock"


def test_normalize_vendor_differences():
    assert _normalize_content([{"type": "text", "text": "你好"}, {"type": "text", "text": "世界"}]) == "你好世界"
    assert _normalize_content(None) == ""
    calls = _normalize_tool_calls([
        {"id": "1", "function": {"name": "query_order", "arguments": '{"order_id": "ORD1"}'}},
        {"id": "2", "name": "create_ticket", "arguments": {"ticket_type": "refund"}},
    ])
    assert calls[0].arguments == {"order_id": "ORD1"}
    assert calls[1].name == "create_ticket"
    usage = _normalize_usage({"input_tokens": 12, "output_tokens": 8})
    assert usage.total_tokens == 20


def test_openai_compatible_request_and_response():
    settings = Settings(LLM_PROVIDER="qwen", LLM_BASE_URL="https://example.com/v1/chat/completions", LLM_API_KEY="secret", LLM_MODEL="qwen-plus")
    provider = OpenAICompatibleProvider(settings)
    assert provider.base_url == "https://example.com/v1"
    fake_response = httpx.Response(
        200,
        json={
            "model": "qwen-plus",
            "choices": [{"message": {"content": [{"type": "text", "text": "已处理"}], "tool_calls": [{"id": "c1", "function": {"name": "query_order", "arguments": "{}"}}]}, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        },
    )
    with patch("httpx.Client.post", return_value=fake_response) as post:
        resp = provider.complete(LLMRequest(messages=[LLMMessage(role="user", content="查订单")]))
    assert resp.content == "已处理"
    assert resp.tool_calls[0].name == "query_order"
    assert resp.usage.total_tokens == 15
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer secret"
    assert post.call_args.args[0] == "https://example.com/v1/chat/completions"


def test_azure_auth_header_profile():
    profile = get_profile("azure")
    assert profile.auth_header == "api-key"
    settings = Settings(LLM_PROVIDER="azure", LLM_API_KEY="az-key", LLM_MODEL="gpt-4o-mini")
    provider = OpenAICompatibleProvider(settings)
    assert provider._headers()["api-key"] == "az-key"


def test_mock_provider_is_deterministic():
    settings = Settings(LLM_PROVIDER="mock")
    provider = build_provider(settings)
    req = LLMRequest(messages=[LLMMessage(role="user", content="退款政策是什么")])
    r1, r2 = provider.complete(req), provider.complete(req)
    assert r1.content == r2.content
    assert "MOCK LLM" in r1.content
    assert r1.usage.total_tokens > 0
