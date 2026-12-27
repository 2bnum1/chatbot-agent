"""API 身份认证与权限检查（Phase 02 基础版，Phase 07 扩展）。"""
from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import Depends, Request

from app.core.config import get_settings
from app.core.errors import AuthenticationError, AuthorizationError
from app.database.repository import Repository
from app.database.session import get_db
from sqlalchemy.orm import Session


class AuthUser(BaseModel):
    id: str
    display_name: str = ""
    role: str = "customer"
    permissions: list[str] = Field(default_factory=list)

    def has(self, permission: str) -> bool:
        return permission in self.permissions


def _extract_api_key(request: Request) -> str | None:
    header = request.headers.get("X-API-Key")
    if header:
        return header.strip()
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def get_current_user(request: Request, db: Session = Depends(get_db)) -> AuthUser:
    repo = Repository(db)
    settings = get_settings()
    key = _extract_api_key(request)
    if settings.API_AUTH_ENABLED or key:
        if not key:
            raise AuthenticationError("缺少 API 凭证（X-API-Key 或 Authorization Bearer）")
        user = repo.get_user_by_api_key(key)
        if user is None:
            raise AuthenticationError("无效或已禁用的 API 凭证")
        return AuthUser(id=user.id, display_name=user.display_name, role=user.role, permissions=user.permissions or [])
    # 开发/测试模式：允许通过 X-User-Id 模拟不同用户，默认 u_demo
    dev_user_id = request.headers.get("X-User-Id", "u_demo")
    user = repo.get_user(dev_user_id)
    if user:
        return AuthUser(id=user.id, display_name=user.display_name, role=user.role, permissions=user.permissions or [])
    return AuthUser(id=dev_user_id, display_name="开发模拟用户", role="customer", permissions=["order:read", "policy:read"])


def require_permission(user: AuthUser, permission: str) -> None:
    if not user.has(permission):
        raise AuthorizationError(f"用户 {user.id} 缺少权限 {permission}", details={"permission": permission})
