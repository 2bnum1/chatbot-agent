"""统一配置管理：所有凭证与供应商差异均来自环境变量/.env，业务代码不写死供应商。"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # 应用
    APP_NAME: str = "Enterprise-Agent-Platform"
    ENV: Literal["development", "testing", "staging", "production"] = "development"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"

    # 模型统一适配层（必须经配置切换）
    LLM_PROVIDER: str = "mock"  # mock | openai | deepseek | qwen | moonshot | zhipu | ollama | azure | custom
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "mock-agent-v1"
    LLM_TEMPERATURE: float = 0.1
    LLM_TIMEOUT: float = 30.0
    LLM_MAX_TOKENS: int = 1024
    LLM_MAX_RETRIES: int = 2
    LLM_AUTH_HEADER: str = ""  # 留空则使用 Authorization: Bearer；如 Azure 使用 api-key
    LLM_EXTRA_HEADERS: str = ""  # JSON 字符串，供应商特定头
    LLM_EXTRA_BODY: str = ""  # JSON 字符串，供应商特定请求体补丁

    # Embedding / Rerank
    EMBEDDING_PROVIDER: Literal["local_hash", "openai"] = "local_hash"
    EMBEDDING_MODEL: str = "local-hash-v1"
    EMBEDDING_DIM: int = 384
    RERANK_PROVIDER: Literal["lexical", "cross_encoder"] = "lexical"
    RERANK_MODEL: str = "lexical-overlap-v1"

    # 基础设施
    DATABASE_URL: str = "postgresql+psycopg://agent:agent@localhost:5432/agent_platform"
    SQLITE_URL: str = "sqlite:///./data/checkpoints/agent_platform.db"  # 本地无 PG 时的降级数据库
    DB_FALLBACK_TO_SQLITE: bool = True  # 非生产环境允许降级 SQLite；生产环境忽略此开关
    CHECKPOINT_BACKEND: Literal["memory", "sqlite", "postgres"] = "sqlite"
    REDIS_URL: str = "redis://localhost:6379/0"
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_COLLECTION: str = "enterprise_kb"
    QDRANT_IN_MEMORY: bool = True  # 本地无 Qdrant 服务时使用 in-memory 向量库

    # 安全
    API_AUTH_ENABLED: bool = False  # production 必须开启
    API_SECRET_KEY: str = "dev-only-change-me"
    JWT_ALGORITHM: str = "HS256"
    TOKEN_TTL_SECONDS: int = 3600
    HITL_APPROVAL_TIMEOUT_SECONDS: int = 600
    TOOL_TIMEOUT_SECONDS: float = 10.0

    # Agent
    AGENT_MAX_STEPS: int = 10
    AGENT_RECURSION_LIMIT: int = 25
    AGENT_TOOL_RETRIES: int = 2
    AGENT_TASK_TIMEOUT_SECONDS: float = 60.0

    # 评测
    EVAL_SEED: int = 42
    LLM_COST_PER_1K_TOKENS: float = 0.0  # 离线 Mock 为 0；真实模型按定价从环境变量配置

    # 可观测性
    OTEL_ENABLED: bool = False
    OTEL_EXPORTER_OTLP_ENDPOINT: str = "http://localhost:4317"
    METRICS_ENABLED: bool = True

    @field_validator("LLM_TEMPERATURE")
    @classmethod
    def check_temperature(cls, v: float) -> float:
        if not 0.0 <= v <= 2.0:
            raise ValueError("LLM_TEMPERATURE must be between 0 and 2")
        return v

    @field_validator("LLM_TIMEOUT")
    @classmethod
    def check_timeout(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("LLM_TIMEOUT must be positive")
        return v

    @property
    def is_mock_llm(self) -> bool:
        return self.LLM_PROVIDER.strip().lower() == "mock" or not self.LLM_API_KEY

    @property
    def is_production(self) -> bool:
        return self.ENV == "production"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
