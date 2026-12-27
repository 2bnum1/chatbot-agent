"""业务工具注册表与统一调用治理：Schema 校验、身份/权限、审批、幂等、超时、重试、日志、结果验证。"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any

import jsonschema
from sqlalchemy.orm import Session

from app.core.errors import (
    AppError,
    ApprovalRequired,
    AuthenticationError,
    AuthorizationError,
    NotFoundError,
    TimeoutError as AppTimeoutError,
    ToolExecutionError,
    ValidationError,
)

ERROR_CODE_TO_CLASS: dict[str, type[AppError]] = {
    "VALIDATION_ERROR": ValidationError,
    "NOT_FOUND": NotFoundError,
    "AUTHORIZATION_ERROR": AuthorizationError,
    "AUTHENTICATION_ERROR": AuthenticationError,
    "TIMEOUT": AppTimeoutError,
    "TOOL_EXECUTION_ERROR": ToolExecutionError,
}
from app.core.ids import idempotency_key
from app.core.logging import get_logger
from app.observability.metrics import TOOL_CALLS, TOOL_LATENCY
from app.observability.tracing import span
from app.database.repository import Repository
from app.database.session import get_session_factory
from app.security.auth import AuthUser
from app.tools.base import Tool, ToolContext, ToolResult, timed_execute

logger = get_logger(__name__)

TRANSIENT_CODES = {"TOOL_EXECUTION_ERROR", "TIMEOUT", "RATE_LIMIT", "LLM_PROVIDER_ERROR"}


class ToolRegistry:
    def __init__(self, db: Session | None = None):
        self._tools: dict[str, Tool] = {}
        self._db = db

    def register(self, tool: Tool) -> None:
        self._tools[tool.spec.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list_specs(self) -> list[dict[str, Any]]:
        return [t.spec.openai_schema() for t in self._tools.values()]

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.spec.name,
                "description": t.spec.description,
                "parameters": t.spec.parameters,
                "required_permission": t.spec.required_permission,
                "sensitive": t.spec.sensitive,
                "timeout_seconds": t.spec.timeout_seconds,
            }
            for t in self._tools.values()
        ]

    def _session(self) -> Session:
        return self._db or get_session_factory()()

    def dispatch(self, name: str, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        with span("tool.dispatch", {"tool": name, "user_id": context.user_id}):
            return self._dispatch(name, arguments, context)

    def _dispatch(self, name: str, arguments: dict[str, Any], context: ToolContext) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            raise ValidationError(f"未知工具: {name}", details={"available": sorted(self._tools)})
        if not isinstance(arguments, dict):
            raise ValidationError("工具参数必须是 JSON 对象")

        # 1. JSON Schema 参数校验
        try:
            jsonschema.validate(instance=arguments, schema=tool.spec.parameters)
        except jsonschema.ValidationError as exc:
            raise ValidationError(f"工具 {name} 参数校验失败: {exc.message}", details={"path": list(exc.path)}) from exc

        if not context.user_id:
            raise AuthenticationError("工具调用缺少用户身份")

        db = self._session()
        repo = Repository(db)
        started = time.perf_counter()
        key = idempotency_key(context.user_id, name, arguments)

        try:
            # 2. 用户权限检查（业务代码强制执行，不依赖 Prompt）
            user = repo.get_user(context.user_id)
            user_obj = AuthUser(
                id=context.user_id,
                display_name=user.display_name if user else "",
                role=user.role if user else "customer",
                permissions=user.permissions or [] if user else [],
            )
            if tool.spec.required_permission and tool.spec.required_permission not in user_obj.permissions:
                repo.add_audit(context.user_id, "tool_denied", resource=name, decision="deny", details={"reason": "missing_permission", "required": tool.spec.required_permission})
                raise AuthorizationError(
                    f"用户 {context.user_id} 无权调用 {name}",
                    details={"required_permission": tool.spec.required_permission},
                )

            # 3. 敏感写操作审批检查
            if tool.spec.sensitive and context.approval_decision != "approved":
                repo.add_audit(context.user_id, "approval_required", resource=name, decision="pending", details={"arguments": arguments, "idempotency_key": key})
                raise ApprovalRequired(
                    f"工具 {name} 属于敏感操作，需要用户确认或审批",
                    details={"tool": name, "arguments": arguments, "idempotency_key": key},
                )

            # 4. 幂等：已成功的相同操作直接返回缓存结果，避免重复执行
            previous = repo.get_tool_log_by_idempotency_key(context.user_id, name, key) if tool.spec.idempotent else None
            if previous is not None:
                logger.info("tool.idempotent_replay", tool=name, user_id=context.user_id, key=key[:12])
                return ToolResult(
                    ok=True,
                    data=previous.result_json,
                    verified=True,
                    metadata={"idempotency_key": key, "replayed_from": previous.id},
                    latency_ms=round((time.perf_counter() - started) * 1000, 2),
                    idempotent_replay=True,
                )

            # 5. 超时 + 受控重试
            last_result: ToolResult | None = None
            attempts = max(1, tool.spec.max_retries + 1)
            for attempt in range(1, attempts + 1):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(timed_execute, tool, arguments, context)
                    try:
                        result = future.result(timeout=tool.spec.timeout_seconds)
                    except FutureTimeout:
                        result = ToolResult(ok=False, error=f"工具 {name} 执行超时", error_code="TIMEOUT")
                    except Exception as exc:  # noqa: BLE001
                        result = ToolResult(ok=False, error=str(exc), error_code="TOOL_EXECUTION_ERROR")

                if result.ok and result.verified:
                    repo.add_tool_log(
                        context.user_id, name, arguments, result.data,
                        status="ok", latency_ms=result.latency_ms, idempotency_key=key, run_id=context.run_id,
                    )
                    repo.add_audit(context.user_id, "tool_call", resource=name, decision="allow", details={"arguments": arguments, "attempt": attempt, "run_id": context.run_id})
                    result.metadata.update({"idempotency_key": key, "attempts": attempt})
                    TOOL_CALLS.labels(tool=name, status="ok").inc()
                    TOOL_LATENCY.labels(tool=name).observe(result.latency_ms / 1000)
                    return result

                last_result = result
                if result.error_code not in TRANSIENT_CODES or attempt == attempts:
                    break
                repo.add_tool_log(
                    context.user_id, name, arguments, {"error": result.error},
                    status="retry", error=result.error, latency_ms=result.latency_ms,
                    idempotency_key=key, run_id=context.run_id,
                )
                logger.warning("tool.retry", tool=name, attempt=attempt, error=result.error)
                time.sleep(0.05 * attempt)

            assert last_result is not None
            repo.add_tool_log(
                context.user_id, name, arguments, {"error": last_result.error},
                status="error", error=last_result.error, latency_ms=last_result.latency_ms,
                idempotency_key=key, run_id=context.run_id,
            )
            repo.add_audit(context.user_id, "tool_failed", resource=name, decision="deny", details={"error": last_result.error, "arguments": arguments})
            TOOL_CALLS.labels(tool=name, status="error").inc()
            exc_cls = ERROR_CODE_TO_CLASS.get(last_result.error_code or "", ToolExecutionError)
            raise exc_cls(last_result.error or f"工具 {name} 执行失败", details={"error_code": last_result.error_code, "attempts": attempts})
        finally:
            if self._db is None:
                db.close()


def get_tool_registry() -> ToolRegistry:
    """默认工具注册表（Phase 05+ 注册业务工具，Phase 04 注册 rag_search）。"""
    from app.tools.defaults import build_default_registry

    return build_default_registry()
