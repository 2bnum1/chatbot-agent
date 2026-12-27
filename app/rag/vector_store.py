"""向量检索存储：Qdrant（内存/远程）及本地 NumPy 降级实现。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from app.core.config import Settings
from app.core.logging import get_logger
from app.rag.chunking import Chunk

logger = get_logger(__name__)


@dataclass
class VectorHit:
    chunk_id: str
    doc_id: str
    doc_name: str
    version: int
    chunk_index: int
    text: str
    score: float
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "doc_name": self.doc_name,
            "version": self.version,
            "chunk_index": self.chunk_index,
            "text": self.text,
            "score": round(self.score, 6),
        }


class VectorStore(ABC):
    @abstractmethod
    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None: ...

    @abstractmethod
    def delete_by_doc(self, doc_id: str) -> None: ...

    @abstractmethod
    def search(self, query_vector: list[float], top_k: int = 20, doc_ids: list[str] | None = None) -> list[VectorHit]: ...

    @abstractmethod
    def all_hits(self) -> list[VectorHit]: ...

    @abstractmethod
    def count(self) -> int: ...


class InMemoryVectorStore(VectorStore):
    """无 Qdrant 服务时的本地降级向量库（余弦相似度）。"""

    def __init__(self, dim: int):
        self.dim = dim
        self._hits: dict[str, VectorHit] = {}
        self._vecs: dict[str, np.ndarray] = {}

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        for chunk, vec in zip(chunks, vectors, strict=True):
            self._hits[chunk.chunk_id] = VectorHit(
                chunk_id=chunk.chunk_id,
                doc_id=chunk.doc_id,
                doc_name=chunk.doc_name,
                version=chunk.version,
                chunk_index=chunk.chunk_index,
                text=chunk.text,
                score=0.0,
                payload={"doc_id": chunk.doc_id, "doc_name": chunk.doc_name, "version": chunk.version},
            )
            self._vecs[chunk.chunk_id] = np.asarray(vec, dtype=np.float64)

    def delete_by_doc(self, doc_id: str) -> None:
        for cid in [k for k, h in self._hits.items() if h.doc_id == doc_id]:
            self._hits.pop(cid, None)
            self._vecs.pop(cid, None)

    def search(self, query_vector: list[float], top_k: int = 20, doc_ids: list[str] | None = None) -> list[VectorHit]:
        q = np.asarray(query_vector, dtype=np.float64)
        q_norm = np.linalg.norm(q)
        if q_norm > 0:
            q = q / q_norm
        allowed = set(doc_ids) if doc_ids else None
        results: list[VectorHit] = []
        for cid, hit in self._hits.items():
            if allowed is not None and hit.doc_id not in allowed:
                continue
            vec = self._vecs[cid]
            norm = np.linalg.norm(vec)
            score = float(np.dot(q, vec) / norm) if norm > 0 else 0.0
            results.append(VectorHit(**{**hit.__dict__, "score": score}))
        results.sort(key=lambda h: h.score, reverse=True)
        return results[:top_k]

    def all_hits(self) -> list[VectorHit]:
        return list(self._hits.values())

    def count(self) -> int:
        return len(self._hits)


class QdrantVectorStore(VectorStore):
    def __init__(self, settings: Settings, dim: int):
        from qdrant_client import QdrantClient, models

        self.models = models
        self.collection = settings.QDRANT_COLLECTION
        self.dim = dim
        if settings.QDRANT_IN_MEMORY:
            self.client = QdrantClient(location=":memory:")
        else:
            try:
                self.client = QdrantClient(url=settings.QDRANT_URL, timeout=3)
                self.client.get_collections()
            except Exception as exc:  # noqa: BLE001
                logger.warning("qdrant.fallback", reason=str(exc)[:200])
                self.client = QdrantClient(location=":memory:")
        collections = {c.name for c in self.client.get_collections().collections}
        if self.collection not in collections:
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
            )

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        if not chunks:
            return
        self.client.upsert(
            collection_name=self.collection,
            points=[
                self.models.PointStruct(
                    id=self._point_id(chunk.chunk_id),
                    vector=vec,
                    payload={
                        "chunk_id": chunk.chunk_id,
                        "doc_id": chunk.doc_id,
                        "doc_name": chunk.doc_name,
                        "version": chunk.version,
                        "chunk_index": chunk.chunk_index,
                        "text": chunk.text,
                    },
                )
                for chunk, vec in zip(chunks, vectors, strict=True)
            ],
        )

    @staticmethod
    def _point_id(chunk_id: str) -> int:
        import hashlib

        return int.from_bytes(hashlib.blake2b(chunk_id.encode("utf-8"), digest_size=8).digest(), "little")

    def delete_by_doc(self, doc_id: str) -> None:
        self.client.delete(
            collection_name=self.collection,
            points_selector=self.models.Filter(
                must=[self.models.FieldCondition(key="doc_id", match=self.models.MatchValue(value=doc_id))]
            ),
        )

    def _to_hit(self, point: Any, score: float) -> VectorHit:
        p = point.payload or {}
        return VectorHit(
            chunk_id=p.get("chunk_id", ""),
            doc_id=p.get("doc_id", ""),
            doc_name=p.get("doc_name", ""),
            version=int(p.get("version", 1)),
            chunk_index=int(p.get("chunk_index", 0)),
            text=p.get("text", ""),
            score=float(score),
            payload=p,
        )

    def search(self, query_vector: list[float], top_k: int = 20, doc_ids: list[str] | None = None) -> list[VectorHit]:
        flt = None
        if doc_ids:
            flt = self.models.Filter(
                must=[self.models.FieldCondition(key="doc_id", match=self.models.MatchAny(any=doc_ids))]
            )
        resp = self.client.query_points(
            collection_name=self.collection,
            query=query_vector,
            limit=top_k,
            query_filter=flt,
            with_payload=True,
        )
        return [self._to_hit(p, p.score) for p in resp.points]

    def all_hits(self) -> list[VectorHit]:
        hits: list[VectorHit] = []
        offset = None
        while True:
            points, offset = self.client.scroll(collection_name=self.collection, limit=100, offset=offset, with_payload=True, with_vectors=False)
            hits.extend(self._to_hit(p, 0.0) for p in points)
            if offset is None:
                break
        return hits

    def count(self) -> int:
        return int(self.client.count(collection_name=self.collection, exact=True).count)


def build_vector_store(settings: Settings, dim: int) -> VectorStore:
    try:
        return QdrantVectorStore(settings, dim)
    except Exception as exc:  # noqa: BLE001
        logger.warning("vector_store.fallback", backend="in_memory", reason=str(exc)[:200])
        return InMemoryVectorStore(dim)
