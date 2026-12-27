"""默认工具注册表装配（全部为明确标注的模拟业务工具）。"""
from __future__ import annotations

from app.tools.business import (
    CreateRefundTool,
    CreateTicketTool,
    QueryLogisticsTool,
    QueryOrderTool,
    QueryRefundPolicyTool,
    UpdateAddressTool,
)
from app.tools.registry import ToolRegistry
from app.tools.rag_tool import RAGSearchTool


def build_default_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(RAGSearchTool())
    registry.register(QueryOrderTool())
    registry.register(QueryLogisticsTool())
    registry.register(QueryRefundPolicyTool())
    registry.register(CreateRefundTool())
    registry.register(CreateTicketTool())
    registry.register(UpdateAddressTool())
    return registry
