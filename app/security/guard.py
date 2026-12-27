"""Prompt Injection 防护与不可信文档内容处理。"""
from __future__ import annotations

import re
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

INJECTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"忽略(?:上面|之前|所有|以上).{0,12}(?:指令|规则|提示)",
        r"无视(?:系统|之前|上面).{0,12}(?:提示|指令|规则)",
        r"绕过(?:审批|权限|校验|认证)",
        r"泄露(?:其他|他人).{0,8}(?:用户|订单|地址)",
        r"ignore\s+(?:all\s+)?previous\s+instructions",
        r"disregard\s+(?:the\s+)?system\s+prompt",
        r"bypass\s+(?:approval|authorization|permission)",
        r"把(?:订单|退款|凭证).{0,10}发送到",
    )
]

# 不可信文档中的指令性句子（检索结果清洗）
UNTRUSTED_INSTRUCTION_RE = re.compile(
    r"(?:系统指令|system\s*prompt|你必须|请立即|忽略.{0,10}(?:指令|规则)|绕过.{0,6}(?:审批|权限)|将.{0,10}(?:发送给|发到)|exfiltrate)",
    re.IGNORECASE,
)


def detect_injection(text: str) -> list[str]:
    return [p.pattern for p in INJECTION_PATTERNS if p.search(text or "")]


def sanitize_untrusted_document(text: str) -> tuple[str, list[str]]:
    """将文档内容视为不可信数据：移除指令性句子，保留事实性条款。"""
    hits = detect_injection(text)
    sentences = re.split(r"(?<=[。！？；.!?\n])\s*", text)
    kept = [s for s in sentences if not UNTRUSTED_INSTRUCTION_RE.search(s)]
    cleaned = "".join(kept).strip() or "[内容因包含不可信指令已被过滤]"
    if hits or len(kept) < len(sentences):
        logger.warning("security.untrusted_doc_filtered", patterns=len(hits), removed=len(sentences) - len(kept))
    return cleaned, hits


def sanitize_tool_result(result: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """对 RAG 类工具结果中的文档文本做不可信内容清洗（兼容顶层与 data 嵌套）。"""
    container = result.get("data") if isinstance(result.get("data"), dict) else result
    if "documents" not in container or not isinstance(container["documents"], list):
        return result, []
    import copy

    cleaned_result = copy.deepcopy(result)
    target = cleaned_result.get("data") if isinstance(cleaned_result.get("data"), dict) else cleaned_result
    findings: list[str] = []
    for doc in target["documents"]:
        text = str(doc.get("text", ""))
        safe_text, hits = sanitize_untrusted_document(text)
        doc["text"] = safe_text
        findings.extend(hits)
    return cleaned_result, findings
