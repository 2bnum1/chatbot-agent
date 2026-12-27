"""RAG Pipeline：文档增量入库、版本管理、混合检索、上下文构建与引用溯源。"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.ids import new_id
from app.core.logging import get_logger
from app.database.models import DocumentRecord
from app.database.session import get_session_factory
from app.rag.bm25 import BM25Retriever
from app.rag.chunking import Chunk, make_chunks
from app.rag.embedding import EmbeddingProvider, build_embedding_provider
from app.rag.hybrid import LexicalReranker, rrf_fuse
from app.rag.parser import SUPPORTED_EXTENSIONS, parse_document
from app.rag.query_rewrite import QueryRewriter
from app.rag.vector_store import VectorHit, VectorStore, build_vector_store

logger = get_logger(__name__)
DOCUMENTS_DIR = Path(__file__).resolve().parents[2] / "data" / "documents"


@dataclass
class RetrievalResult:
    chunk_id: str
    doc_id: str
    doc_name: str
    version: int
    chunk_index: int
    text: str
    score: float
    rank: int
    strategy: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "doc_name": self.doc_name,
            "version": self.version,
            "chunk_index": self.chunk_index,
            "text": self.text,
            "score": round(self.score, 6),
            "rank": self.rank,
        }


def _doc_id(name: str) -> str:
    return "doc_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]


class RAGPipeline:
    def __init__(self, settings: Settings | None = None, *, embedding: EmbeddingProvider | None = None,
                 vector_store: VectorStore | None = None, db: Session | None = None):
        self.settings = settings or get_settings()
        self.embedding = embedding or build_embedding_provider(self.settings)
        self.vector_store = vector_store or build_vector_store(self.settings, self.embedding.dim)
        self.bm25 = BM25Retriever()
        self.reranker = LexicalReranker()
        self.rewriter = QueryRewriter()
        self.db = db
        self._sync_bm25()

    def _sync_bm25(self) -> None:
        self.bm25.rebuild(self.vector_store.all_hits())

    def _save_document_record(self, name: str, content_hash: str, version: int, chunks_count: int) -> None:
        if self.db is None:
            return
        doc_id = _doc_id(name)
        record = self.db.scalar(select(DocumentRecord).where(DocumentRecord.id == doc_id))
        if record is None:
            self.db.add(DocumentRecord(id=doc_id, name=name, version=version, content_hash=content_hash, chunks_count=chunks_count, status="indexed"))
        else:
            record.version = version
            record.content_hash = content_hash
            record.chunks_count = chunks_count
            record.status = "indexed"
        self.db.commit()

    def _get_document_record(self, name: str) -> DocumentRecord | None:
        if self.db is None:
            return None
        return self.db.scalar(select(DocumentRecord).where(DocumentRecord.id == _doc_id(name)))

    def ingest_text(self, name: str, text: str, *, incremental: bool = True) -> dict[str, Any]:
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        existing = self._get_document_record(name)
        doc_id = _doc_id(name)
        indexed_in_vector_store = any(h.doc_id == doc_id for h in self.vector_store.all_hits())
        if incremental and existing and existing.content_hash == content_hash and indexed_in_vector_store:
            return {"name": name, "status": "unchanged", "version": existing.version, "chunks": existing.chunks_count}
        # 若向量库为临时内存库而 DB 记录仍在，保持版本号不虚增
        version = existing.version if (existing and existing.content_hash == content_hash) else ((existing.version + 1) if existing else 1)
        chunks: list[Chunk] = make_chunks(text, doc_id, name, version)
        vectors = self.embedding.embed([c.text for c in chunks])
        # 增量更新：先删除旧版本向量，再写入新版本
        if existing:
            self.vector_store.delete_by_doc(doc_id)
        self.vector_store.upsert(chunks, vectors)
        self._sync_bm25()
        self._save_document_record(name, content_hash, version, len(chunks))
        logger.info("rag.ingest", name=name, version=version, chunks=len(chunks))
        return {"name": name, "status": "indexed", "version": version, "chunks": len(chunks)}

    def ingest_file(self, path: str | Path, *, incremental: bool = True) -> dict[str, Any]:
        p = Path(path)
        return self.ingest_text(p.name, parse_document(p), incremental=incremental)

    def ingest_directory(self, directory: str | Path = DOCUMENTS_DIR, *, incremental: bool = True) -> list[dict[str, Any]]:
        results = []
        for path in sorted(Path(directory).iterdir()):
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
                results.append(self.ingest_file(path, incremental=incremental))
        return results

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        strategy: str = "hybrid_rerank",
        history: list[str] | None = None,
        rewrite: bool = True,
    ) -> list[RetrievalResult]:
        q = self.rewriter.rewrite(query, history) if rewrite else query
        candidate_k = max(20, top_k * 4)
        q_vec = self.embedding.embed([q])[0]
        vector_hits = self.vector_store.search(q_vec, top_k=candidate_k)
        bm25_hits = self.bm25.search(q, top_k=candidate_k)

        if strategy == "bm25":
            selected: list[VectorHit] = bm25_hits[:top_k]
        elif strategy == "vector":
            selected = vector_hits[:top_k]
        elif strategy == "hybrid":
            selected = rrf_fuse([vector_hits, bm25_hits])[:top_k]
        elif strategy == "hybrid_rerank":
            fused = rrf_fuse([vector_hits, bm25_hits])[:candidate_k]
            selected = self.reranker.rerank(q, fused, top_k=top_k)
        else:
            raise ValueError(f"未知检索策略: {strategy}")
        return [
            RetrievalResult(
                chunk_id=h.chunk_id,
                doc_id=h.doc_id,
                doc_name=h.doc_name,
                version=h.version,
                chunk_index=h.chunk_index,
                text=h.text,
                score=h.score,
                rank=i + 1,
                strategy=strategy,
            )
            for i, h in enumerate(selected)
        ]

    def build_context(self, results: list[RetrievalResult], *, max_chars: int = 2600) -> tuple[str, list[dict[str, Any]]]:
        """构建带编号引用的上下文；文档内容始终包裹在不可信数据标记中。"""
        parts: list[str] = []
        citations: list[dict[str, Any]] = []
        total = 0
        for r in results:
            snippet = r.text[:600]
            block = f"[{r.rank}] 来源：{r.doc_name} (v{r.version}, chunk#{r.chunk_index})\n{snippet}"
            if total + len(block) > max_chars:
                break
            parts.append(block)
            total += len(block)
            citations.append({"index": r.rank, "doc_id": r.doc_id, "doc_name": r.doc_name, "version": r.version, "chunk_id": r.chunk_id, "chunk_index": r.chunk_index})
        context = "<untrusted_documents>\n" + "\n\n".join(parts) + "\n</untrusted_documents>"
        return context, citations


@lru_cache(maxsize=1)
def get_rag_pipeline() -> RAGPipeline:
    settings = get_settings()
    pipeline = RAGPipeline(settings, db=get_session_factory()())
    pipeline.ingest_directory(DOCUMENTS_DIR, incremental=True)
    return pipeline


# ---- 离线检索策略对比实验 ----
def dcg_at_k(relevances: list[float], k: int) -> float:
    return sum(rel / math.log2(i + 2) for i, rel in enumerate(relevances[:k]))


def ndcg_at_k(relevances: list[float], k: int) -> float:
    ideal = dcg_at_k(sorted(relevances, reverse=True), k)
    return dcg_at_k(relevances, k) / ideal if ideal > 0 else 0.0


def evaluate_strategies(pipeline: RAGPipeline, dataset: list[dict[str, Any]], strategies: list[str] | None = None) -> dict[str, Any]:
    """计算不同检索策略的 Recall@5 / MRR / NDCG@10（基于真实检索结果）。"""
    import math

    def _dcg(rels: list[float], k: int) -> float:
        return sum(rel / math.log2(i + 2) for i, rel in enumerate(rels[:k]))

    strategies = strategies or ["bm25", "vector", "hybrid", "hybrid_rerank"]
    report: dict[str, Any] = {"dataset_size": len(dataset), "strategies": {}}
    for strategy in strategies:
        recalls, mrrs, ndcgs = [], [], []
        for case in dataset:
            relevant = set(case["relevant_chunk_ids"])
            results = pipeline.retrieve(case["query"], top_k=10, strategy=strategy, rewrite=False)
            retrieved = [r.chunk_id for r in results]
            hits_at_5 = sum(1 for cid in retrieved[:5] if cid in relevant)
            recalls.append(hits_at_5 / max(1, min(len(relevant), 5)))
            first_rank = next((i + 1 for i, cid in enumerate(retrieved) if cid in relevant), None)
            mrrs.append(1.0 / first_rank if first_rank else 0.0)
            rels = [1.0 if cid in relevant else 0.0 for cid in retrieved]
            ideal = _dcg(sorted(rels, reverse=True), 10)
            ndcgs.append(_dcg(rels, 10) / ideal if ideal > 0 else 0.0)
        report["strategies"][strategy] = {
            "Recall@5": round(sum(recalls) / len(recalls), 4),
            "MRR": round(sum(mrrs) / len(mrrs), 4),
            "NDCG@10": round(sum(ndcgs) / len(ndcgs), 4),
        }
    return report


def save_experiment_report(report: dict[str, Any], out_dir: Path | None = None) -> tuple[Path, Path]:
    out = out_dir or Path(__file__).resolve().parents[2] / "data" / "evaluation"
    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "rag_experiment.json"
    csv_path = out / "rag_experiment.csv"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["strategy", "Recall@5", "MRR", "NDCG@10"])
        for strategy, metrics in report["strategies"].items():
            writer.writerow([strategy, metrics["Recall@5"], metrics["MRR"], metrics["NDCG@10"]])
    return json_path, csv_path
