"""统一业务异常与错误码。"""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    code: str = "INTERNAL_ERROR"
    status_code: int = 500

    def __init__(self, message: str, *, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class ValidationError(AppError):
    code = "VALIDATION_ERROR"
    status_code = 422


class AuthenticationError(AppError):
    code = "AUTHENTICATION_ERROR"
    status_code = 401


class AuthorizationError(AppError):
    code = "AUTHORIZATION_ERROR"
    status_code = 403


class NotFoundError(AppError):
    code = "NOT_FOUND"
    status_code = 404


class ToolExecutionError(AppError):
    code = "TOOL_EXECUTION_ERROR"
    status_code = 500


class TimeoutError(AppError):
    code = "TIMEOUT"
    status_code = 504


class ApprovalRequired(AppError):
    code = "APPROVAL_REQUIRED"
    status_code = 428


class ProviderError(AppError):
    code = "LLM_PROVIDER_ERROR"
    status_code = 502
