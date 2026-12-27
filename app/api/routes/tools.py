"""工具目录接口（供前端与 MCP 客户端发现）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from app.security.auth import AuthUser, get_current_user
from app.tools.registry import get_tool_registry

router = APIRouter(prefix="/api/v1/tools", tags=["tools"])


@router.get("")
def list_tools(_user: AuthUser = Depends(get_current_user)):
    return {
        "notice": "所有业务工具均使用模拟数据与 Mock API，不连接真实企业系统",
        "tools": get_tool_registry().list_tools(),
    }
