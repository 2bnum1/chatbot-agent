"""业务工具抽象与统一结果模型。"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field


class ToolContext(BaseModel):
    user_id: str
    session_id: str = ""
    run_id: str = ""
    trace_id: str = ""
    approval_decision: str | None = None  # approved | rejected
    approval_id: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    error_code: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    latency_ms: float = 0.0
    verified: bool = True
    idempotent_replay: bool = False

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump()


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    required_permission: str = ""
    sensitive: bool = False
    timeout_seconds: float = 10.0
    max_retries: int = 2
    idempotent: bool = True  # 是否启用成功结果的幂等重放；知识检索等读工具应关闭
    mock_data_notice: str = "模拟数据，非真实企业系统"
    tags: list[str] = field(default_factory=list)

    def openai_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class Tool(ABC):
    spec: ToolSpec

    @abstractmethod
    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        """执行工具核心逻辑，只处理已通过校验/授权/幂等检查的请求。"""

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        """执行结果验证：子类可覆盖以做更强校验。"""
        return isinstance(result, dict) and "mock_data" in result


def timed_execute(tool: Tool, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
    started = time.perf_counter()
    try:
        data = tool.execute(arguments, context)
        verified = tool.verify_result(data, arguments)
        return ToolResult(ok=True, data=data, verified=verified, latency_ms=round((time.perf_counter() - started) * 1000, 2))
    except Exception as exc:  # noqa: BLE001
        return ToolResult(
            ok=False,
            error=str(exc),
            error_code=getattr(exc, "code", "TOOL_EXECUTION_ERROR"),
            metadata={"status_code": getattr(exc, "status_code", 500)},
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )
