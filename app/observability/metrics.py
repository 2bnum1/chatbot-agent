"""Prometheus 指标定义与采集。"""
from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

AGENT_RUNS = Counter("eap_agent_runs_total", "Agent 任务执行次数", ["status", "intent"])
TOOL_CALLS = Counter("eap_tool_calls_total", "工具调用次数", ["tool", "status"])
APPROVALS = Counter("eap_approvals_total", "审批次数", ["decision"])
AGENT_LATENCY = Histogram("eap_agent_latency_seconds", "Agent 端到端耗时", ["status"], buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10))
TOOL_LATENCY = Histogram("eap_tool_latency_seconds", "工具执行耗时", ["tool"], buckets=(0.005, 0.01, 0.05, 0.1, 0.5, 1, 5))
LLM_TOKENS = Counter("eap_llm_tokens_total", "LLM token 消耗", ["provider"])
ACTIVE_TASKS = Gauge("eap_active_tasks", "当前进行中的任务数")


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
