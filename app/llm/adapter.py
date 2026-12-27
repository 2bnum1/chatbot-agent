"""OpenAI-compatible 统一适配实现：处理供应商差异、重试、归一化与指标。"""
from __future__ import annotations

import json
import time
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import Settings
from app.core.errors import ProviderError
from app.core.logging import get_logger
from app.llm.base import (
    LLMMessage,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    ToolCall,
)
from app.llm.providers import ProviderProfile, get_profile
from app.llm.mock import MockLLMProvider

logger = get_logger(__name__)


def _normalize_content(value: Any) -> str:
    """OpenAI 返回 str；部分兼容网关返回 [{'type':'text','text':...}] 或 None。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        return "".join(parts)
    return str(value)


def _normalize_tool_calls(raw_calls: list[dict[str, Any]] | None) -> list[ToolCall]:
    result: list[ToolCall] = []
    for index, item in enumerate(raw_calls or []):
        func = item.get("function") or {}
        name = func.get("name") or item.get("name") or ""
        if not name:
            continue
        args = func.get("arguments", item.get("arguments", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args) if args.strip() else {}
            except json.JSONDecodeError:
                args = {"_raw_arguments": args}
        if not isinstance(args, dict):
            args = {}
        result.append(ToolCall(id=str(item.get("id") or f"call_{index}"), name=name, arguments=args))
    return result


def _serialize_message(message: LLMMessage) -> dict[str, Any]:
    data = message.model_dump(exclude_none=True, exclude={"tool_calls"})
    if message.tool_calls:
        data["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)},
            }
            for tc in message.tool_calls
        ]
    return data


def _normalize_usage(raw: dict[str, Any] | None) -> LLMUsage:
    raw = raw or {}
    prompt = int(raw.get("prompt_tokens") or raw.get("input_tokens") or 0)
    completion = int(raw.get("completion_tokens") or raw.get("output_tokens") or 0)
    return LLMUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=int(raw.get("total_tokens") or (prompt + completion)),
    )


class OpenAICompatibleProvider(LLMProvider):
    """通过 HTTP 直接调用 OpenAI-compatible Chat Completions API。"""

    def __init__(self, settings: Settings, profile: ProviderProfile | None = None):
        self.settings = settings
        self.profile = profile or get_profile(settings.LLM_PROVIDER)
        self.name = self.profile.name
        self.base_url = (settings.LLM_BASE_URL or self.profile.default_base_url).rstrip("/")
        if self.base_url.endswith("/chat/completions"):
            self.base_url = self.base_url[: -len("/chat/completions")]
        self.api_key = settings.LLM_API_KEY
        self.model = settings.LLM_MODEL or self.profile.default_chat_model
        try:
            self.extra_headers = json.loads(settings.LLM_EXTRA_HEADERS) if settings.LLM_EXTRA_HEADERS else {}
            self.extra_body = json.loads(settings.LLM_EXTRA_BODY) if settings.LLM_EXTRA_BODY else {}
        except json.JSONDecodeError as exc:
            raise ValueError("LLM_EXTRA_HEADERS / LLM_EXTRA_BODY 必须是合法 JSON") from exc

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.extra_headers}
        auth = self.settings.LLM_AUTH_HEADER or self.profile.auth_header
        if ":" in auth:
            key_name, prefix = auth.split(":", 1)
            headers[key_name.strip()] = f"{prefix.strip()} {self.api_key}".strip()
        elif self.api_key:
            headers[auth.strip()] = self.api_key
        return headers

    @retry(
        retry=retry_if_exception_type((httpx.TransportError, ProviderError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.2, max=2),
        reraise=True,
    )
    def complete(self, request: LLMRequest) -> LLMResponse:
        started = time.perf_counter()
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [_serialize_message(m) for m in request.messages],
            "temperature": self.settings.LLM_TEMPERATURE if request.temperature is None else request.temperature,
            "max_tokens": self.settings.LLM_MAX_TOKENS if request.max_tokens is None else request.max_tokens,
        }
        if self.profile.requires_stream_false:
            payload["stream"] = False
        if request.tools and self.profile.supports_tools:
            payload["tools"] = request.tools
        if request.tool_choice is not None and self.profile.supports_tools:
            payload["tool_choice"] = request.tool_choice
        if request.response_format and self.profile.supports_response_format:
            payload["response_format"] = request.response_format
        payload.update(self.extra_body)
        payload.update(request.extra)

        url = f"{self.base_url}/chat/completions"
        timeout = request.timeout or self.settings.LLM_TIMEOUT
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise ProviderError(f"模型供应商临时不可用: HTTP {resp.status_code}", details={"body": resp.text[:500]})
            if resp.status_code >= 400:
                raise ProviderError(
                    f"模型供应商返回错误: HTTP {resp.status_code}",
                    details={"body": resp.text[:500], "url": url},
                )
            data = resp.json()
        except httpx.HTTPError as exc:
            raise ProviderError(f"模型请求失败: {exc}") from exc

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        result = LLMResponse(
            content=_normalize_content(message.get("content")),
            tool_calls=_normalize_tool_calls(message.get("tool_calls")),
            usage=_normalize_usage(data.get("usage")),
            model=str(data.get("model") or self.model),
            provider=self.name,
            finish_reason=choice.get("finish_reason"),
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
            raw=data,
        )
        logger.debug("llm.complete", provider=self.name, model=result.model, latency_ms=result.latency_ms, tokens=result.usage.total_tokens)
        return result


def build_provider(settings: Settings) -> LLMProvider:
    """根据配置构建统一模型适配实例；不依赖任何硬编码业务供应商。"""
    provider_name = settings.LLM_PROVIDER.strip().lower()
    if provider_name == "mock" or not settings.LLM_API_KEY:
        return MockLLMProvider(settings)
    profile = get_profile(provider_name)
    return OpenAICompatibleProvider(settings, profile)


class LLMClient:
    """业务层统一入口：屏蔽底层供应商与 mock 差异。"""

    def __init__(self, settings: Settings | None = None, provider: LLMProvider | None = None):
        self.settings = settings or Settings()
        self.provider = provider or build_provider(self.settings)

    @property
    def provider_name(self) -> str:
        return self.provider.name

    def complete(self, request: LLMRequest) -> LLMResponse:
        response = self.provider.complete(request)
        if not response.provider:
            response.provider = self.provider.name
        return response

    def complete_text(self, prompt: str, *, system: str | None = None, **kwargs: Any) -> LLMResponse:
        messages: list[LLMMessage] = []
        if system:
            messages.append(LLMMessage(role="system", content=system))
        messages.append(LLMMessage(role="user", content=prompt))
        return self.complete(LLMRequest(messages=messages, **kwargs))
