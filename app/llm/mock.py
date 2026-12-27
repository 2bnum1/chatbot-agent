"""确定性 Mock 模型供应商（模拟数据/离线复现用，不连接任何真实模型服务）。

用途：在没有外部 API Key 的情况下，让 Agent / RAG / 评测链路可端到端复现。
生产环境请通过 LLM_PROVIDER 切换到真实 OpenAI-compatible 供应商。
"""
from __future__ import annotations

import hashlib
import time
from typing import Any

from app.core.config import Settings
from app.llm.base import LLMMessage, LLMProvider, LLMRequest, LLMResponse, LLMUsage


class MockLLMProvider(LLMProvider):
    name = "mock"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = settings.LLM_MODEL or "mock-agent-v1"

    def _last_user_text(self, messages: list[LLMMessage]) -> str:
        for msg in reversed(messages):
            if msg.role == "user" and msg.content:
                return msg.content
        return ""

    def complete(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        text = self._last_user_text(request.messages)
        override = request.extra.get("mock_content")
        if override is not None:
            content = str(override)
        else:
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
            content = (
                f"[MOCK LLM 模拟响应 | ref={digest}] 已收到您的需求：{text[:120]}\n"
                "当前运行在离线确定性 Mock 模型模式，未调用真实外部模型或企业系统。"
            )
        prompt_tokens = max(1, sum(len(m.content or "") for m in request.messages) // 2)
        completion_tokens = max(1, len(content) // 2)
        return LLMResponse(
            content=content,
            usage=LLMUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
            ),
            model=self.model,
            provider=self.name,
            finish_reason="stop",
            latency_ms=round((time.perf_counter() - started) * 1000, 3),
            raw={"mock": True, "note": "确定性离线模拟模型，非真实 LLM 输出"},
        )
