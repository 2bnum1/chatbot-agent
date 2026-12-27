"""混合检索：RRF 融合 + 词法/语义 Rerank。"""
from __future__ import annotations

from collections import defaultdict

from app.rag.tokenizer import tokenize
from app.rag.vector_store import VectorHit


def rrf_fuse(result_lists: list[list[VectorHit]], k: int = 60) -> list[VectorHit]:
    """Reciprocal Rank Fusion：按各路排名累加 1/(k+rank)。"""
    scores: dict[str, float] = defaultdict(float)
    hits: dict[str, VectorHit] = {}
    for results in result_lists:
        for rank, hit in enumerate(results, start=1):
            scores[hit.chunk_id] += 1.0 / (k + rank)
            hits[hit.chunk_id] = hit
    ordered = sorted(hits.keys(), key=lambda cid: scores[cid], reverse=True)
    return [VectorHit(**{**hits[cid].__dict__, "score": scores[cid]}) for cid in ordered]


class LexicalReranker:
    """离线可复现 Rerank：query/chunk 词项覆盖率 + 紧邻词对命中 + BM25 归一化辅助。"""

    name = "lexical-overlap-v1"

    def rerank(self, query: str, hits: list[VectorHit], top_k: int = 5) -> list[VectorHit]:
        q_tokens = list(dict.fromkeys(tokenize(query)))
        q_set = set(q_tokens)
        q_bigrams = {(q_tokens[i], q_tokens[i + 1]) for i in range(len(q_tokens) - 1)}
        scored: list[VectorHit] = []
        for hit in hits:
            d_tokens = tokenize(f"{hit.doc_name} {hit.text}")
            d_set = set(d_tokens)
            d_bigrams = {(d_tokens[i], d_tokens[i + 1]) for i in range(len(d_tokens) - 1)}
            coverage = len(q_set & d_set) / max(1, len(q_set))
            pair_bonus = len(q_bigrams & d_bigrams) / max(1, len(q_bigrams))
            # 标题命中加权
            title_bonus = 0.05 if q_set & set(tokenize(hit.doc_name)) else 0.0
            score = 0.65 * coverage + 0.25 * pair_bonus + 0.10 * hit.score + title_bonus
            scored.append(VectorHit(**{**hit.__dict__, "score": round(score, 6)}))
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:top_k]


class APIReranker:
    """兼容 OpenAI-compatible rerank 接口的可选实现（供应商差异归一化）。"""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 10.0):
        import httpx

        self.url = base_url.rstrip("/") + "/rerank"
        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
        self.model = model
        self.timeout = timeout
        self._httpx = httpx

    def rerank(self, query: str, hits: list[VectorHit], top_k: int = 5) -> list[VectorHit]:
        if not hits:
            return []
        with self._httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                self.url,
                headers=self.headers,
                json={"model": self.model, "query": query, "documents": [h.text for h in hits], "top_n": top_k},
            )
            resp.raise_for_status()
            data = resp.json()
        scored: list[VectorHit] = []
        for item in data.get("results", []):
            idx = int(item.get("index", 0))
            if 0 <= idx < len(hits):
                scored.append(VectorHit(**{**hits[idx].__dict__, "score": float(item.get("relevance_score", 0.0))}))
        return scored[:top_k]
