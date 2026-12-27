"""OpenAI-compatible 模型供应商配置档案。

不同供应商的 API 差异全部收敛在此与 OpenAICompatibleProvider 中，
业务代码只依赖 LLMProvider 抽象。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderProfile:
    name: str
    default_base_url: str
    default_chat_model: str
    auth_header: str = "Authorization: Bearer"
    # 部分网关不支持 response_format / tools 等字段时在此声明
    supports_response_format: bool = True
    supports_tools: bool = True
    requires_stream_false: bool = False


PROVIDER_PROFILES: dict[str, ProviderProfile] = {
    "openai": ProviderProfile("openai", "https://api.openai.com/v1", "gpt-4o-mini"),
    "deepseek": ProviderProfile("deepseek", "https://api.deepseek.com/v1", "deepseek-chat"),
    "qwen": ProviderProfile("qwen", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "moonshot": ProviderProfile("moonshot", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    "zhipu": ProviderProfile("zhipu", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
    "ollama": ProviderProfile("ollama", "http://localhost:11434/v1", "qwen2.5:7b", supports_response_format=False),
    "azure": ProviderProfile("azure", "https://YOUR_RESOURCE.openai.azure.com/openai/deployments/YOUR_DEPLOYMENT", "gpt-4o-mini", auth_header="api-key"),
    "custom": ProviderProfile("custom", "", "custom-model"),
    "mock": ProviderProfile("mock", "mock://local", "mock-agent-v1"),
}


def get_profile(name: str) -> ProviderProfile:
    key = name.strip().lower()
    return PROVIDER_PROFILES.get(key, PROVIDER_PROFILES["custom"])
