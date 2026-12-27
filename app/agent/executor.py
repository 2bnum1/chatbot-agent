"""Executor：按计划逐步骤调用工具，处理审批请求与受控失败。"""
from __future__ import annotations

import time
from typing import Any

from app.core.errors import AppError, ApprovalRequired
from app.core.logging import get_logger
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)


class ToolExecutor:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def execute_step(self, step: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        started = time.perf_counter()
        tool_name = step["tool"]
        arguments = step.get("args", {})
        try:
            result = self.registry.dispatch(tool_name, arguments, context)
            return {
                "tool": tool_name,
                "arguments": arguments,
                "status": "ok",
                "data": result.data,
                "verified": result.verified,
                "idempotent_replay": result.idempotent_replay,
                "latency_ms": result.latency_ms,
                "message": "",
            }
        except ApprovalRequired as exc:
            logger.info("agent.approval_required", tool=tool_name, user_id=context.user_id)
            return {
                "tool": tool_name,
                "arguments": arguments,
                "status": "awaiting_approval",
                "data": {},
                "error": exc.message,
                "details": exc.details,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        except AppError as exc:
            logger.warning("agent.tool_error", tool=tool_name, code=exc.code, error=exc.message)
            return {
                "tool": tool_name,
                "arguments": arguments,
                "status": "error",
                "data": {},
                "error": exc.message,
                "error_code": exc.code,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        except Exception as exc:  # noqa: BLE001
            logger.exception("agent.tool_unexpected_error", tool=tool_name)
            return {
                "tool": tool_name,
                "arguments": arguments,
                "status": "error",
                "data": {},
                "error": str(exc),
                "error_code": "TOOL_EXECUTION_ERROR",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            }
