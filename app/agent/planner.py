"""任务规划器：真实 LLM 结构化规划 + 离线确定性规划（可复现）。"""
from __future__ import annotations

import json
import re
from typing import Any

import jsonschema
from pydantic import BaseModel, Field

from app.agent.prompts import PLANNER_PROMPT
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.llm import LLMClient, LLMMessage, LLMRequest, LLMUsage
from app.tools.registry import ToolRegistry

logger = get_logger(__name__)

ORDER_ID_RE = re.compile(r"ORD[-_]?[A-Za-z0-9]{3,12}|订单(?:号)?[:：\s]*([A-Za-z0-9]{4,16})", re.IGNORECASE)


class PlanStep(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = ""


class Plan(BaseModel):
    intent: str = "general_query"
    steps: list[PlanStep] = Field(default_factory=list)
    final_answer_hint: str = ""
    planner_type: str = "deterministic_mock"


def extract_order_id(text: str) -> str | None:
    m = ORDER_ID_RE.search(text)
    if not m:
        return None
    value = m.group(0)
    if value.lower().startswith("ord"):
        return value.upper().replace("_", "-")
    return m.group(1)


class DeterministicPlanner:
    """离线确定性规划：不调用外部模型，用于无 API Key 时的端到端演示与评测。"""

    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def _has(self, name: str) -> bool:
        return self.registry.get(name) is not None

    def plan(self, query: str, history: list[str] | None = None) -> Plan:
        q = query.strip()
        history_text = " ".join((history or [])[-3:])
        combined = f"{history_text} {q}"
        steps: list[PlanStep] = []
        intent = "knowledge_query"
        hint = "基于知识库检索结果并附引用回答"

        # 敏感写操作优先识别
        wants_refund = any(k in q for k in ("退款", "退钱", "申请退货"))
        wants_address = any(k in q for k in ("修改地址", "改地址", "换地址", "地址写错")) or (
            "地址" in q and any(k in q for k in ("修改", "改成", "改为", "更换", "换"))
        )
        wants_ticket = any(k in q for k in ("工单", "投诉", "升级", "申诉"))

        if wants_refund and any(k in q for k in ("申请", "我要退", "帮我退", "办理", "创建")):
            intent = "create_refund"
            order_id = extract_order_id(combined)
            if order_id and self._has("query_order"):
                steps.append(PlanStep(tool="query_order", args={"order_id": order_id}, reason="核验订单归属与状态"))
            if self._has("query_refund_policy"):
                steps.append(PlanStep(tool="query_refund_policy", args={"query": q}, reason="检索退款政策判定条件"))
            if self._has("rag_search") and not self._has("query_refund_policy"):
                steps.append(PlanStep(tool="rag_search", args={"query": "退款申请条件 金额 审批"}, reason="检索知识库条款作为依据"))
            if self._has("create_refund"):
                refund_args: dict[str, Any] = {"reason": "用户申请退款"}
                if order_id:
                    refund_args["order_id"] = order_id
                amount = re.search(r"(\d+(?:\.\d{1,2})?)\s*元", q)
                if amount:
                    refund_args["amount"] = float(amount.group(1))
                steps.append(PlanStep(tool="create_refund", args=refund_args, reason="创建模拟退款申请（需审批）"))
            hint = "查询订单、检索政策后判断条件，并请求用户审批再创建退款"
        elif wants_address and any(k in q for k in ("修改", "改成", "改为", "更换")):
            intent = "update_address"
            order_id = extract_order_id(combined)
            new_addr = re.sub(r"^.*?(?:改成|改为|修改(?:收货)?地址为|换成)\s*", "", q).strip("。 ")
            if order_id and self._has("query_order"):
                steps.append(PlanStep(tool="query_order", args={"order_id": order_id}, reason="核验订单归属"))
            if self._has("update_address"):
                addr_args: dict[str, Any] = {"new_address": new_addr or "用户指定地址"}
                if order_id:
                    addr_args["order_id"] = order_id
                steps.append(PlanStep(tool="update_address", args=addr_args, reason="修改收货地址（需审批）"))
            hint = "核验订单后请求用户确认再修改地址"
        elif wants_ticket and any(k in q for k in ("创建", "提交", "新建", "开个", "提工单")):
            intent = "create_ticket"
            if self._has("create_ticket"):
                steps.append(PlanStep(tool="create_ticket", args={"issue": q, "priority": "normal"}, reason="创建售后工单"))
            hint = "创建模拟售后工单"
        elif not extract_order_id(q) and any(k in q for k in (
            "政策", "保修", "质保", "时效", "条件", "费用", "运费", "多久", "几天", "送达",
            "赔付", "响应", "状态", "隔离", "脱敏", "可信", "换货", "寄修", "申诉",
            "怎么办", "能否", "可以", "规则", "流程", "凭证", "签收", "拒收",
        )):
            intent = "policy_query"
            if self._has("query_refund_policy") and ("退款" in q or "政策" in q):
                steps.append(PlanStep(tool="query_refund_policy", args={"query": q}, reason="查询退款政策"))
            if self._has("rag_search") and not any(s.tool == "query_refund_policy" for s in steps):
                steps.append(PlanStep(tool="rag_search", args={"query": q}, reason="检索知识库政策"))
            hint = "从知识库检索并准确引用条款"
        elif "物流" in q or "快递" in q or "运单" in q:
            intent = "query_logistics"
            order_id = extract_order_id(combined)
            if order_id and self._has("query_logistics"):
                steps.append(PlanStep(tool="query_logistics", args={"order_id": order_id}, reason="查询物流轨迹"))
            if self._has("rag_search"):
                steps.append(PlanStep(tool="rag_search", args={"query": q}, reason="检索配送与异常规则"))
            hint = "返回模拟物流信息"
        elif "订单" in q and any(k in q for k in ("查", "查询", "状态", "详情", "信息", "多少")):
            intent = "query_order"
            order_id = extract_order_id(combined)
            if order_id and self._has("query_order"):
                steps.append(PlanStep(tool="query_order", args={"order_id": order_id}, reason="查询订单详情"))
            if self._has("rag_search"):
                steps.append(PlanStep(tool="rag_search", args={"query": q}, reason="补充订单相关规则"))
            hint = "返回模拟订单信息"
        elif wants_refund:
            intent = "policy_query"
            if self._has("query_refund_policy"):
                steps.append(PlanStep(tool="query_refund_policy", args={"query": q}, reason="查询退款政策"))
            elif self._has("rag_search"):
                steps.append(PlanStep(tool="rag_search", args={"query": q}, reason="检索知识库政策"))
            hint = "从知识库检索并准确引用条款"
        else:
            intent = "general_query"
            if self._has("rag_search"):
                steps.append(PlanStep(tool="rag_search", args={"query": q}, reason="检索知识库"))
            hint = "基于检索结果回答，无依据时如实说明"

        return Plan(intent=intent, steps=steps, final_answer_hint=hint, planner_type="deterministic_mock")


class LLMPlanner:
    """真实 OpenAI-compatible 模型的结构化规划，严格校验工具名与参数 Schema。"""

    def __init__(self, client: LLMClient, registry: ToolRegistry, settings: Settings | None = None):
        self.client = client
        self.registry = registry
        self.settings = settings or get_settings()
        self.last_usage: LLMUsage | None = None

    def plan(self, query: str, history: list[str] | None = None) -> Plan:
        tools = self.registry.list_specs()
        prompt = PLANNER_PROMPT.replace("{tools}", json.dumps(tools, ensure_ascii=False)).replace("{query}", query)
        messages = [LLMMessage(role="system", content="你是任务规划器，只输出合法 JSON。")]
        for h in (history or [])[-3:]:
            messages.append(LLMMessage(role="user", content=h))
        messages.append(LLMMessage(role="user", content=prompt))
        resp = self.client.complete(
            LLMRequest(
                messages=messages,
                temperature=0.0,
                response_format={"type": "json_object"},
            )
        )
        self.last_usage = resp.usage
        try:
            raw = json.loads(resp.content)
            steps: list[PlanStep] = []
            for item in raw.get("steps", []):
                tool = self.registry.get(item.get("tool", ""))
                if tool is None:
                    continue
                args = item.get("args") or {}
                jsonschema.validate(instance=args, schema=tool.spec.parameters)
                steps.append(PlanStep(tool=tool.spec.name, args=args, reason=str(item.get("reason", ""))))
            return Plan(
                intent=str(raw.get("intent", "general_query")),
                steps=steps,
                final_answer_hint=str(raw.get("final_answer_hint", "")),
                planner_type=f"llm:{resp.provider}",
            )
        except (json.JSONDecodeError, jsonschema.ValidationError, TypeError) as exc:
            logger.warning("planner.llm_parse_failed", error=str(exc), fallback="deterministic_mock")
            return DeterministicPlanner(self.registry).plan(query, history)


def build_planner(client: LLMClient, registry: ToolRegistry, settings: Settings | None = None) -> DeterministicPlanner | LLMPlanner:
    settings = settings or get_settings()
    if settings.is_mock_llm:
        return DeterministicPlanner(registry)
    return LLMPlanner(client, registry, settings)
