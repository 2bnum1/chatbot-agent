"""敏感信息脱敏：日志、审计、工具入参落库前统一处理。"""
from __future__ import annotations

import re
from typing import Any

PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)(\d{4})(\d{4})(?!\d)")
ID_CARD_RE = re.compile(r"(?<!\d)(\d{6})\d{8}(\d{3}[\dXx])(?!\d)")
BANK_CARD_RE = re.compile(r"(?<!\d)(\d{4})\d{8,11}(\d{4})(?!\d)")
EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def redact_text(text: str) -> str:
    if not isinstance(text, str):
        return text
    text = ID_CARD_RE.sub(r"\1********\2", text)
    text = BANK_CARD_RE.sub(r"\1********\2", text)
    text = PHONE_RE.sub(r"\1****\3", text)
    text = EMAIL_RE.sub(lambda m: f"{m.group(1)[0]}***@{m.group(2)}", text)
    return text


def redact_dict(value: Any, _depth: int = 0) -> Any:
    if _depth > 8:
        return "[truncated]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(k): redact_dict(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_dict(v, _depth + 1) for v in value]
    return value
