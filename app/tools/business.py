"""六个模拟业务工具：订单、物流、退款政策、退款申请、售后工单、地址修改。"""
from __future__ import annotations

import re
from typing import Any

from app.rag.pipeline import get_rag_pipeline
from app.tools.base import Tool, ToolContext, ToolSpec
from app.tools.mock_data import get_mock_db

ORDER_ID_PROP = {"type": "string", "pattern": "^[A-Za-z0-9_-]{4,32}$", "description": "订单号，如 ORD-1001"}


class QueryOrderTool(Tool):
    spec = ToolSpec(
        name="query_order",
        description="查询当前用户自己的模拟订单信息（商品、金额、状态、地址、签收日期）。",
        parameters={"type": "object", "properties": {"order_id": ORDER_ID_PROP}, "required": ["order_id"], "additionalProperties": False},
        required_permission="order:read",
        tags=["order", "read"],
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        order = get_mock_db().get_order(arguments["order_id"], context.user_id)
        return {"mock_data": True, "order": order}

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return result.get("mock_data") is True and result.get("order", {}).get("order_id") == arguments.get("order_id")


class QueryLogisticsTool(Tool):
    spec = ToolSpec(
        name="query_logistics",
        description="查询当前用户订单的模拟物流单号、承运商与轨迹。",
        parameters={"type": "object", "properties": {"order_id": ORDER_ID_PROP}, "required": ["order_id"], "additionalProperties": False},
        required_permission="logistics:read",
        tags=["logistics", "read"],
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        log = get_mock_db().get_logistics(arguments["order_id"], context.user_id)
        return {"mock_data": True, "logistics": log}

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return result.get("mock_data") is True and result.get("logistics", {}).get("order_id") == arguments.get("order_id")


class QueryRefundPolicyTool(Tool):
    spec = ToolSpec(
        name="query_refund_policy",
        description="从企业知识库检索退款政策条款，返回带来源引用的原文片段。",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 500, "description": "政策相关问题"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 8, "default": 3},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        required_permission="policy:read",
        idempotent=False,
        tags=["policy", "rag"],
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        pipeline = get_rag_pipeline()
        results = pipeline.retrieve(f"退款政策 {arguments['query']}", top_k=arguments.get("top_k", 3))
        _, citations = pipeline.build_context(results)
        return {"mock_data": True, "documents": [r.to_dict() for r in results], "citations": citations}

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return result.get("mock_data") is True and isinstance(result.get("documents"), list) and bool(result["documents"])


class CreateRefundTool(Tool):
    spec = ToolSpec(
        name="create_refund",
        description="为当前用户订单创建模拟退款申请（敏感写操作，必须经过用户确认/审批）。",
        parameters={
            "type": "object",
            "properties": {
                "order_id": ORDER_ID_PROP,
                "amount": {"type": "number", "exclusiveMinimum": 0, "description": "退款金额"},
                "reason": {"type": "string", "minLength": 1, "maxLength": 300, "default": "用户申请退款"},
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
        required_permission="refund:create",
        sensitive=True,
        tags=["refund", "write", "sensitive"],
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        order = get_mock_db().get_order(arguments["order_id"], context.user_id)
        amount = float(arguments.get("amount") if arguments.get("amount") is not None else order["amount"])
        return get_mock_db().create_refund(
            order_id=arguments["order_id"],
            user_id=context.user_id,
            amount=amount,
            reason=arguments.get("reason", "用户申请退款"),
        )

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        if result.get("mock_data") is not True or not result.get("refund_id") or result.get("order_id") != arguments["order_id"]:
            return False
        if arguments.get("amount") is not None and float(result.get("amount", 0)) != float(arguments["amount"]):
            return False
        return True


class CreateTicketTool(Tool):
    spec = ToolSpec(
        name="create_ticket",
        description="为当前用户创建模拟售后工单。",
        parameters={
            "type": "object",
            "properties": {
                "issue": {"type": "string", "minLength": 2, "maxLength": 500, "description": "问题描述"},
                "priority": {"type": "string", "enum": ["normal", "urgent", "critical"], "default": "normal"},
                "order_id": {**ORDER_ID_PROP, "description": "可选订单号，提供时校验归属"},
            },
            "required": ["issue"],
            "additionalProperties": False,
        },
        required_permission="ticket:create",
        tags=["ticket", "write"],
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        return get_mock_db().create_ticket(
            user_id=context.user_id,
            issue=arguments["issue"],
            priority=arguments.get("priority", "normal"),
            order_id=arguments.get("order_id"),
        )

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return result.get("mock_data") is True and bool(result.get("ticket_id")) and result.get("issue") == arguments["issue"]


class UpdateAddressTool(Tool):
    spec = ToolSpec(
        name="update_address",
        description="修改未发货订单的模拟收货地址（敏感写操作，必须经过用户确认/审批）。",
        parameters={
            "type": "object",
            "properties": {
                "order_id": ORDER_ID_PROP,
                "new_address": {"type": "string", "minLength": 4, "maxLength": 200, "description": "新的收货地址"},
            },
            "required": ["order_id", "new_address"],
            "additionalProperties": False,
        },
        required_permission="address:update",
        sensitive=True,
        tags=["address", "write", "sensitive"],
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        return get_mock_db().update_address(arguments["order_id"], context.user_id, arguments["new_address"])

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return result.get("mock_data") is True and result.get("new_address") == arguments["new_address"]


def extract_order_id(text: str) -> str | None:
    m = re.search(r"ORD[-_]?[A-Za-z0-9]{3,12}", text, re.IGNORECASE)
    return m.group(0).upper().replace("_", "-") if m else None
