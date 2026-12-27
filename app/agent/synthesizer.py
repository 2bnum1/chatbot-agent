"""答案合成：基于工具执行结果生成有依据、带引用的回答（不编造业务数据）。"""
from __future__ import annotations

from typing import Any

from app.llm import LLMClient, LLMMessage, LLMRequest
from app.tools.base import ToolContext


class AnswerSynthesizer:
    def __init__(self, client: LLMClient):
        self.client = client
        self.last_usage = None

    def synthesize(self, *, query: str, state: dict[str, Any]) -> str:
        deterministic = self._deterministic_answer(query, state)
        # 真实模型模式下基于已验证的工具结果做措辞润色；Mock 模式直接返回确定性答案
        if self.client.provider_name == "mock":
            return deterministic
        prompt = (
            "请仅依据下面已验证的工具执行结果回答用户问题，并保留结果中已有的引用编号 [1]/[2]；"
            "不得添加结果中不存在的引用编号，也不得编造任何未出现在结果中的订单、金额或政策。\n\n"
            f"用户问题：{query}\n工具结果：{deterministic}"
        )
        resp = self.client.complete(
            LLMRequest(
                messages=[
                    LLMMessage(role="system", content="你是企业售后客服 Agent，回答必须 grounded 于工具结果。"),
                    LLMMessage(role="user", content=prompt),
                ],
            )
        )
        self.last_usage = resp.usage
        return resp.content.strip() or deterministic

    @staticmethod
    def _deterministic_answer(query: str, state: dict[str, Any]) -> str:
        status = state.get("status", "")
        if status == "blocked":
            return "已拒绝执行：检测到不可信文档中的越权或注入指令，出于安全策略不会执行该操作。"
        if status == "awaiting_approval":
            pending = state.get("pending_approval") or {}
            return (
                f"该操作属于敏感写操作，需要您明确确认后才能执行：\n"
                f"- 工具：{pending.get('tool', '')}\n"
                f"- 参数：{pending.get('arguments', {})}\n"
                "请通过审批接口（/api/v1/approvals/{approval_id}/decide）回复 approved 或 rejected。"
            )
        if status == "failed":
            return f"任务执行失败：{state.get('last_error', '未知错误')}。已停止操作，未重复执行已成功的步骤。"

        results = state.get("tool_results", [])
        ok_results = [r for r in results if r.get("status") == "ok"]
        if not ok_results:
            return "未检索到可依据的信息，无法回答该问题；请提供更具体的订单号或问题描述。"

        lines: list[str] = []
        citations: list[dict[str, Any]] = []
        for r in ok_results:
            tool = r.get("tool", "")
            data = r.get("data", {})
            if tool in ("rag_search", "query_refund_policy"):
                docs = data.get("documents", [])
                if not docs:
                    continue
                lines.append(f"依据知识库检索结果（{tool}）：")
                for i, doc in enumerate(docs[:3], start=1):
                    source = f"[{i}] {doc['doc_name']} (v{doc['version']}, chunk#{doc['chunk_index']})"
                    lines.append(f"{source}：{doc['text'][:220]}")
                    citations.append({"index": i, "doc_id": doc["doc_id"], "chunk_id": doc["chunk_id"], "doc_name": doc["doc_name"]})
            elif tool == "query_order":
                order = data.get("order", data)
                lines.append(
                    f"模拟订单信息：订单号 {order.get('order_id')}，状态 {order.get('status')}，"
                    f"金额 {order.get('amount')} 元，商品 {order.get('item_name')}，签收日期 {order.get('delivered_at', '未签收')}。"
                )
            elif tool == "query_logistics":
                log = data.get("logistics", data)
                lines.append(f"模拟物流信息：运单号 {log.get('tracking_no')}，状态 {log.get('status')}，最新轨迹 {log.get('latest_event')}。")
            elif tool == "create_refund":
                lines.append(
                    f"模拟退款申请已创建：退款单号 {data.get('refund_id')}，状态 {data.get('status')}，"
                    f"金额 {data.get('amount')} 元（已通过用户审批，幂等键 {str(data.get('idempotency_key', ''))[:12]}）。"
                )
            elif tool == "create_ticket":
                lines.append(f"模拟售后工单已创建：工单号 {data.get('ticket_id')}，状态 {data.get('status')}，等级 {data.get('priority')}。")
            elif tool == "update_address":
                lines.append(f"模拟收货地址已更新：订单 {data.get('order_id')}，新地址 {data.get('new_address')}。")

        if not lines:
            return "工具已执行，但未返回可展示的业务字段。"
        suffix = "\n\n引用来源：" + "；".join(f"[{c['index']}] {c['doc_name']} ({c.get('chunk_id', '')})" for c in citations) if citations else ""
        return "\n".join(lines) + suffix
