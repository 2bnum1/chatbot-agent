"""PDF / DOCX / Markdown / TXT 文档解析与文本清洗。"""
from __future__ import annotations

import html
import re
from pathlib import Path

from app.core.errors import ValidationError

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".markdown", ".txt"}


def clean_text(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _parse_pdf(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _parse_docx(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _parse_markdown(path: Path) -> str:
    raw = path.read_text(encoding="utf-8")
    # 先去除代码块围栏和标题标记，保留正文与标题文字
    raw = re.sub(r"```.*?```", " ", raw, flags=re.S)
    raw = re.sub(r"^#{1,6}\s*", "", raw, flags=re.M)
    raw = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", raw)
    raw = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", raw)
    return raw


def parse_document(path: str | Path) -> str:
    p = Path(path)
    if not p.is_file():
        raise ValidationError(f"文档不存在: {p}")
    ext = p.suffix.lower()
    if ext == ".pdf":
        raw = _parse_pdf(p)
    elif ext == ".docx":
        raw = _parse_docx(p)
    elif ext in (".md", ".markdown"):
        raw = _parse_markdown(p)
    elif ext == ".txt":
        raw = p.read_text(encoding="utf-8")
    else:
        raise ValidationError(f"不支持的文档格式: {ext}", details={"supported": sorted(SUPPORTED_EXTENSIONS)})
    return clean_text(raw)
