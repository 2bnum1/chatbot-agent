"""MCP Server：通过 MCP 协议暴露模拟业务工具，含身份认证、参数校验与权限控制。"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

import jsonschema
from mcp.server.fastmcp import FastMCP

from app.core.errors import AppError
from app.core.logging import get_logger
from app.database.repository import Repository
from app.database.session import get_session_factory
from app.tools.base import ToolContext
from app.tools.defaults import build_default_registry

logger = get_logger(__name__)
mcp = FastMCP("enterprise-agent-mock-tools")
_REGISTRY = build_default_registry()


def authenticate_from_env() -> str:
    """MCP Server 进程启动时从环境变量读取并校验身份，凭证不出现在工具参数中。"""
    user_id = os.environ.get("MCP_USER_ID", "")
    api_key = os.environ.get("MCP_API_KEY", "")
    if not user_id or not api_key:
        raise PermissionError("MCP Server 缺少 MCP_USER_ID / MCP_API_KEY")
    with get_session_factory()() as db:
        user = Repository(db).get_user_by_api_key(api_key)
    if user is None or user.id != user_id:
        raise PermissionError("MCP 身份认证失败：凭证与用户不匹配")
    return user.id


def _invoke(tool_name: str, arguments: dict[str, Any], approval_decision: str | None = None) -> dict[str, Any]:
    try:
        user_id = authenticate_from_env()
        tool = _REGISTRY.get(tool_name)
        if tool is None:
            raise AppError(f"MCP 工具不存在: {tool_name}", details={"code": "NOT_FOUND"})
        jsonschema.validate(instance=arguments, schema=tool.spec.parameters)
        result = _REGISTRY.dispatch(
            tool_name,
            arguments,
            ToolContext(user_id=user_id, approval_decision=approval_decision, extra={"transport": "mcp"}),
        )
        return {"ok": True, "tool": tool_name, "data": result.data, "verified": result.verified, "idempotent_replay": result.idempotent_replay}
    except jsonschema.ValidationError as exc:
        return {"ok": False, "tool": tool_name, "error_code": "VALIDATION_ERROR", "error": exc.message}
    except AppError as exc:
        return {"ok": False, "tool": tool_name, "error_code": exc.code, "error": exc.message}
    except Exception as exc:  # noqa: BLE001
        logger.exception("mcp.tool_error", tool=tool_name)
        return {"ok": False, "tool": tool_name, "error_code": "MCP_INTERNAL_ERROR", "error": str(exc)}


@mcp.tool(name="query_order", description="查询当前用户自己的模拟订单信息")
def query_order(order_id: str) -> dict:
    return _invoke("query_order", {"order_id": order_id})


@mcp.tool(name="query_logistics", description="查询当前用户订单的模拟物流轨迹")
def query_logistics(order_id: str) -> dict:
    return _invoke("query_logistics", {"order_id": order_id})


@mcp.tool(name="query_refund_policy", description="从知识库检索退款政策条款")
def query_refund_policy(query: str, top_k: int = 3) -> dict:
    return _invoke("query_refund_policy", {"query": query, "top_k": top_k})


@mcp.tool(name="rag_search", description="检索企业售后知识库")
def rag_search(query: str, top_k: int = 5) -> dict:
    return _invoke("rag_search", {"query": query, "top_k": top_k})


@mcp.tool(name="create_refund", description="创建模拟退款申请（敏感写操作，需审批）")
def create_refund(order_id: str, amount: float | None = None, reason: str = "用户申请退款", approval_decision: str | None = None) -> dict:
    args: dict[str, Any] = {"order_id": order_id, "reason": reason}
    if amount is not None:
        args["amount"] = amount
    return _invoke("create_refund", args, approval_decision)


@mcp.tool(name="create_ticket", description="创建模拟售后工单")
def create_ticket(issue: str, priority: str = "normal", order_id: str | None = None) -> dict:
    args: dict[str, Any] = {"issue": issue, "priority": priority}
    if order_id:
        args["order_id"] = order_id
    return _invoke("create_ticket", args)


@mcp.tool(name="update_address", description="修改未发货订单的模拟收货地址（敏感写操作，需审批）")
def update_address(order_id: str, new_address: str, approval_decision: str | None = None) -> dict:
    return _invoke("update_address", {"order_id": order_id, "new_address": new_address}, approval_decision)


def main() -> None:
    from app.core.logging import configure_logging

    configure_logging(os.environ.get("LOG_LEVEL", "INFO"), "json", stream=sys.stderr)
    authenticate_from_env()
    logger.info("mcp.server.start", transport="stdio", tools=len(_REGISTRY.list_tools()))
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
