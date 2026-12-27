"""MCP 工具发现与调用接口。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.errors import AuthenticationError
from app.database.repository import Repository
from app.database.session import get_db
from app.mcp.client import MCPClient
from app.security.auth import AuthUser, get_current_user

router = APIRouter(prefix="/api/v1/mcp", tags=["mcp"])


def _credentials(request: Request, user: AuthUser, db: Session) -> tuple[str, str]:
    api_key = request.headers.get("X-API-Key") or (request.headers.get("Authorization", "")[7:].strip() if request.headers.get("Authorization", "").lower().startswith("bearer ") else "")
    if not api_key:
        # 开发模式使用模拟用户的占位 key；生产模式必须提供真实凭证
        record = Repository(db).get_user(user.id)
        api_key = record.api_key if record else ""
    if not api_key:
        raise AuthenticationError("无法解析 MCP 调用凭证")
    return user.id, api_key


class MCPCallRequest(BaseModel):
    tool: str = Field(min_length=1)
    arguments: dict = Field(default_factory=dict)
    approval_decision: str | None = None


@router.get("/tools")
def discover_tools(request: Request, db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    uid, key = _credentials(request, user, db)
    return {"transport": "stdio", "notice": "通过真实 MCP 协议发现，全部业务数据为模拟数据", "tools": MCPClient(uid, key).list_tools()}


@router.post("/call")
def call_tool(req: MCPCallRequest, request: Request, db: Session = Depends(get_db), user: AuthUser = Depends(get_current_user)):
    uid, key = _credentials(request, user, db)
    args = dict(req.arguments)
    if req.approval_decision:
        args["approval_decision"] = req.approval_decision
    return MCPClient(uid, key).call_tool(req.tool, args)
