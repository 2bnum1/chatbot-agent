"""RAG 知识检索工具：让 Agent 通过工具调用获取带引用的知识库内容。"""
from __future__ import annotations

from typing import Any

from app.rag.pipeline import get_rag_pipeline
from app.tools.base import Tool, ToolContext, ToolSpec


class RAGSearchTool(Tool):
    spec = ToolSpec(
        name="rag_search",
        description="检索企业售后知识库（退款政策、物流、工单流程、保修、隐私），返回带来源引用的条款。",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "description": "检索问题"},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        required_permission="policy:read",
        sensitive=False,
        idempotent=False,  # 知识库可能更新版本，每次检索都实时执行
        timeout_seconds=15.0,
        tags=["rag", "knowledge"],
    )

    def execute(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        pipeline = get_rag_pipeline()
        results = pipeline.retrieve(arguments["query"], top_k=arguments.get("top_k", 5), history=context.extra.get("history"))
        _, citations = pipeline.build_context(results)
        return {
            "mock_data": True,
            "query": arguments["query"],
            "documents": [r.to_dict() for r in results],
            "citations": citations,
        }

    def verify_result(self, result: dict[str, Any], arguments: dict[str, Any]) -> bool:
        return isinstance(result.get("documents"), list) and bool(result.get("mock_data"))
