"""BM25 关键词检索（基于 rank-bm25 + 中英文分词）。"""
from __future__ import annotations

from rank_bm25 import BM25Okapi

from app.rag.tokenizer import tokenize
from app.rag.vector_store import VectorHit


class BM25Retriever:
    def __init__(self, hits: list[VectorHit] | None = None):
        self._hits: list[VectorHit] = []
        self._index: BM25Okapi | None = None
        if hits:
            self.rebuild(hits)

    def rebuild(self, hits: list[VectorHit]) -> None:
        self._hits = list(hits)
        corpus = [tokenize(f"{h.doc_name} {h.text}") for h in self._hits]
        self._index = BM25Okapi(corpus) if corpus and any(corpus) else None
        if self._index is not None:
            # rank-bm25 在极小语料上可能得到 idf<=0（全部词项出现在半数文档），
            # 设置正下限保证关键词命中仍可区分。
            floor = max(0.25 * self._index.average_idf, 0.1)
            for word, idf in list(self._index.idf.items()):
                if idf <= 0:
                    self._index.idf[word] = floor

    def search(self, query: str, top_k: int = 20) -> list[VectorHit]:
        if self._index is None or not self._hits:
            return []
        scores = self._index.get_scores(tokenize(query))
        ranked = sorted(range(len(self._hits)), key=lambda i: scores[i], reverse=True)
        return [
            VectorHit(**{**self._hits[i].__dict__, "score": float(scores[i])})
            for i in ranked[:top_k]
            if scores[i] > 0
        ]
