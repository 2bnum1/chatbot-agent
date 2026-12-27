"""MCP Client：通过 stdio MCP 协议发现并调用 MCP Server 暴露的业务工具。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.core.errors import AppError, AuthenticationError
from app.core.logging import get_logger
from app.tools.base import Tool, ToolContext, ToolSpec
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)
ROOT = Path(__file__).resolve().parents[2]

# 工具权限/敏感策略（服务端同样强制执行，客户端元数据用于 HITL 与规划）
MCP_TOOL_POLICY: dict[str, dict[str, Any]] = {
    "query_order": {"permission": "order:read", "sensitive": False, "description": "查询当前用户自己的模拟订单信息"},
    "query_logistics": {"permission": "logistics:read", "sensitive": False, "description": "查询当前用户订单的模拟物流轨迹"},
    "query_refund_policy": {"permission": "policy:read", "sensitive": False, "description": "从知识库检索退款政策条款"},
    "rag_search": {"permission": "policy:read", "sensitive": False, "description": "检索企业售后知识库"},
    "create_refund": {"permission": "refund:create", "sensitive": True, "description": "创建模拟退款申请（敏感写操作，需审批）"},
    "create_ticket": {"permission": "ticket:create", "sensitive": False, "description": "创建模拟售后工单"},
    "update_address": {"permission": "address:update", "sensitive": True, "description": "修改未发货订单的模拟收货地址（敏感写操作，需审批）"},
}


class MCPClient:
    def __init__(self, user_id: str, api_key: str, *, server_module: str = "app.mcp.server", extra_env: dict[str, str] | None = None):
        if not user_id or not api_key:
            raise AuthenticationError("MCP Client 需要 user_id 与 api_key")
        self.user_id = user_id
        self.api_key = api_key
        self.server_module = server_module
        self.extra_env = extra_env or {}

    def _server_params(self) -> StdioServerParameters:
        env = dict(os.environ)
        env["MCP_USER_ID"] = self.user_id
        env["MCP_API_KEY"] = self.api_key
        env.update(self.extra_env)
        env.setdefault("PYTHONPATH", str(ROOT))
        return StdioServerParameters(
            command=sys.executable,
            args=["-m", self.server_module],
            env=env,
            cwd=str(ROOT),
        )

    @asynccontextmanager
    async def session(self):
        async with stdio_client(self._server_params()) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                yield client

    async def _list_tools_async(self) -> list[dict[str, Any]]:
        async with self.session() as client:
            resp = await client.list_tools()
            return [
                {"name": t.name, "description": t.description or "", "inputSchema": t.inputSchema or {}}
                for t in resp.tools
            ]

    async def _call_tool_async(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with self.session() as client:
            result = await client.call_tool(name, arguments)
            texts = [c.text for c in result.content if getattr(c, "type", "") == "text" and hasattr(c, "text")]
            if not texts:
                raise AppError(f"MCP 工具 {name} 未返回文本内容")
            try:
                return json.loads(texts[0])
            except json.JSONDecodeError as exc:
                raise AppError(f"MCP 工具 {name} 返回非 JSON 内容: {texts[0][:200]}") from exc

    def _verify_identity(self) -> None:
        """在进程内先校验凭证，避免无效凭证以 Connection closed 形式暴露。"""
        from app.database.repository import Repository
        from app.database.session import get_session_factory

        with get_session_factory()() as db:
            user = Repository(db).get_user_by_api_key(self.api_key)
        if user is None or user.id != self.user_id:
            raise AuthenticationError("MCP 身份认证失败：凭证与用户不匹配")

    def list_tools(self) -> list[dict[str, Any]]:
        self._verify_identity()
        return asyncio.run(self._list_tools_async())

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self._verify_identity()
        payload = asyncio.run(self._call_tool_async(name, arguments))
        if not payload.get("ok"):
            code = payload.get("error_code", "MCP_TOOL_ERROR")
            raise AppError(payload.get("error", "MCP 工具调用失败"), details={"error_code": code, "tool": name})
        return payload


class MCPToolAdapter(Tool):
    """将 MCP Server 暴露的工具包装为 Agent ToolRegistry 可调用的 Tool。"""

    def __init__(self, spec: ToolSpec, client: MCPClient):
        self.spec = spec
        self.client = client

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        args = dict(arguments)
        if self.spec.sensitive:
            args["approval_decision"] = context.approval_decision
        payload = self.client.call_tool(self.spec.name, args)
        return payload["data"]

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return isinstance(result, dict) and result.get("mock_data") is True


def build_mcp_registry(user_id: str, api_key: str, *, extra_env: dict[str, str] | None = None) -> ToolRegistry:
    client = MCPClient(user_id, api_key, extra_env=extra_env)
    discovered = client.list_tools()
    registry = ToolRegistry()
    for tool in discovered:
        name = tool["name"]
        policy = MCP_TOOL_POLICY.get(name)
        if policy is None:
            logger.warning("mcp.unknown_tool_skipped", name=name)
            continue
        spec = ToolSpec(
            name=name,
            description=tool["description"],
            parameters=tool["inputSchema"],
            required_permission=policy["permission"],
            sensitive=policy["sensitive"],
            idempotent=name not in ("rag_search", "query_refund_policy"),
            timeout_seconds=30.0,
            tags=["mcp"],
        )
        registry.register(MCPToolAdapter(spec, client))
    logger.info("mcp.tools_discovered", count=len(registry.list_tools()), user_id=user_id)
    return registry
