"""Embedding 统一抽象：本地确定性哈希向量（离线可复现）与 OpenAI-compatible Embedding API。"""
from __future__ import annotations

import hashlib
import math
from abc import ABC, abstractmethod

import httpx
import numpy as np

from app.core.config import Settings
from app.core.errors import ProviderError
from app.rag.tokenizer import tokenize


class EmbeddingProvider(ABC):
    name: str = "base"
    dim: int = 384

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """批量向量化，返回与输入等长的 L2 归一化向量列表。"""


class LocalHashEmbedding(EmbeddingProvider):
    """确定性特征哈希向量：char n-gram + 词 token，适合离线实验与无外部凭证环境。"""

    def __init__(self, dim: int = 384):
        self.name = "local-hash-v1"
        self.dim = dim

    def _features(self, text: str) -> list[str]:
        tokens = tokenize(text)
        chars = [c for c in text.lower() if "\u4e00" <= c <= "\u9fff" or c.isalnum()]
        bigrams = [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]
        return tokens + chars + bigrams

    def embed_one(self, text: str) -> list[float]:
        vec = np.zeros(self.dim, dtype=np.float64)
        for feat in self._features(text):
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec.tolist()

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_one(t) for t in texts]


class OpenAICompatibleEmbedding(EmbeddingProvider):
    """通过 OpenAI-compatible /embeddings 接口向量化，复用统一模型配置。"""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.name = f"openai-compatible:{settings.EMBEDDING_MODEL}"
        self.dim = settings.EMBEDDING_DIM
        base = (settings.LLM_BASE_URL or "https://api.openai.com/v1").rstrip("/")
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        self.url = f"{base}/embeddings"
        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {settings.LLM_API_KEY}"}

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            with httpx.Client(timeout=self.settings.LLM_TIMEOUT) as client:
                resp = client.post(self.url, headers=self.headers, json={"model": self.settings.EMBEDDING_MODEL, "input": texts})
            if resp.status_code >= 400:
                raise ProviderError(f"Embedding API 错误: HTTP {resp.status_code}", details={"body": resp.text[:300]})
            data = resp.json()["data"]
            ordered = sorted(data, key=lambda x: x.get("index", 0))
            return [self._normalize(item["embedding"]) for item in ordered]
        except httpx.HTTPError as exc:
            raise ProviderError(f"Embedding 请求失败: {exc}") from exc

    @staticmethod
    def _normalize(vec: list[float]) -> list[float]:
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec] if norm > 0 else vec


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.EMBEDDING_PROVIDER == "openai" and settings.LLM_API_KEY:
        return OpenAICompatibleEmbedding(settings)
    return LocalHashEmbedding(settings.EMBEDDING_DIM)
