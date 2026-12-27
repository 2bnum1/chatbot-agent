"""中英文混合分词：BM25 / 词法重排 / 本地哈希向量共用。"""
from __future__ import annotations

import re

import jieba

_WORD_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def tokenize(text: str) -> list[str]:
    if not text:
        return []
    tokens: list[str] = []
    for chunk in jieba.lcut(text.lower()):
        chunk = chunk.strip()
        if not chunk:
            continue
        for word in _WORD_RE.findall(chunk):
            if len(word) > 1 or word.isdigit():
                tokens.append(word)
        if re.search(r"[\u4e00-\u9fff]", chunk):
            tokens.append(chunk)
    return tokens
