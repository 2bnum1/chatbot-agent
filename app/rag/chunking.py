"""面向中文/英文策略文档的递归切分：优先按段落与句子边界，带重叠窗口。"""
from __future__ import annotations

import re
from dataclasses import dataclass

_SENT_SPLIT = re.compile(r"(?<=[。！？；.!?;])\s*")


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    doc_name: str
    version: int
    chunk_index: int
    text: str


def split_text(text: str, chunk_size: int = 220, overlap: int = 40) -> list[str]:
    if chunk_size <= overlap or chunk_size < 50:
        raise ValueError("chunk_size 必须大于 overlap 且不小于 50")
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    units: list[str] = []
    for para in paragraphs:
        sentences = _SENT_SPLIT.split(para)
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            while len(sentence) > chunk_size:
                units.append(sentence[:chunk_size])
                sentence = sentence[chunk_size - overlap :]
            if sentence:
                units.append(sentence)

    chunks: list[str] = []
    buffer = ""
    for unit in units:
        if not buffer:
            buffer = unit
        elif len(buffer) + len(unit) + 1 <= chunk_size:
            buffer = f"{buffer}\n{unit}"
        else:
            chunks.append(buffer.strip())
            tail = buffer[-overlap:] if overlap > 0 else ""
            buffer = f"{tail}{unit}".strip()
            if len(buffer) > chunk_size:
                chunks.append(buffer[:chunk_size].strip())
                buffer = buffer[chunk_size - overlap :].strip()
    if buffer.strip():
        chunks.append(buffer.strip())
    return chunks


def make_chunks(text: str, doc_id: str, doc_name: str, version: int, *, chunk_size: int = 220, overlap: int = 40) -> list[Chunk]:
    return [
        Chunk(
            chunk_id=f"{doc_id}:v{version}:c{i}",
            doc_id=doc_id,
            doc_name=doc_name,
            version=version,
            chunk_index=i,
            text=piece,
        )
        for i, piece in enumerate(split_text(text, chunk_size, overlap))
    ]
