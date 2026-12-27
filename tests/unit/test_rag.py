"""Phase 03 RAG 单元测试。"""
from __future__ import annotations

import math

import pytest

from app.core.config import Settings
from app.core.ids import new_id
from app.rag.bm25 import BM25Retriever
from app.rag.chunking import make_chunks, split_text
from app.rag.embedding import build_embedding_provider
from app.rag.hybrid import LexicalReranker, rrf_fuse
from app.rag.parser import clean_text, parse_document
from app.rag.pipeline import RAGPipeline, dcg_at_k, ndcg_at_k
from app.rag.vector_store import InMemoryVectorStore, QdrantVectorStore, VectorHit


def test_parser_and_clean():
    assert clean_text("  <b>你好</b>\r\n\r\n\r\n  世界\x00 ") == "你好\n\n世界"
    text = parse_document("data/documents/refund_policy.md")
    assert "七天无理由退款" in text
    assert "#" not in text


def test_chunking_overlap():
    chunks = split_text("这是第一句话。这是第二句话。这是第三句话。" * 20, chunk_size=120, overlap=20)
    assert len(chunks) > 1
    assert all(len(c) <= 120 for c in chunks)
    cs = make_chunks("退款政策说明。", "doc_1", "refund_policy.md", 2)
    assert cs[0].chunk_id == "doc_1:v2:c0"


def test_embedding_and_qdrant_store():
    settings = Settings(QDRANT_IN_MEMORY=True)
    emb = build_embedding_provider(settings)
    v1, v2 = emb.embed(["退款政策 七天无理由", "物流配送 时效"])
    assert len(v1) == settings.EMBEDDING_DIM
    assert abs(sum(x * x for x in v1) - 1.0) < 1e-6
    assert emb.embed(["退款政策 七天无理由"])[0] == v1

    store = QdrantVectorStore(settings, emb.dim)
    chunks = make_chunks("七天无理由退款条件：签收后七天内商品完好。", "doc_1", "refund_policy.md", 1)
    store.upsert(chunks, emb.embed([c.text for c in chunks]))
    assert store.count() == 1
    hits = store.search(v1, top_k=5)
    assert hits[0].doc_id == "doc_1"
    store.delete_by_doc("doc_1")
    assert store.count() == 0


def test_bm25_rrf_and_rerank():
    def hit(cid: str, text: str, score: float) -> VectorHit:
        return VectorHit(chunk_id=cid, doc_id="d1", doc_name="refund_policy.md", version=1, chunk_index=0, text=text, score=score)

    a, b = hit("c1", "七天无理由退款政策", 0.9), hit("c2", "物流配送时效说明", 0.8)
    fused = rrf_fuse([[a, b], [a, b]])
    assert fused[0].chunk_id == "c1"
    tied = rrf_fuse([[b, a], [a, b]])
    assert tied[0].score == tied[1].score  # 对称排名 RRF 分数相等
    bm25 = BM25Retriever([a, b])
    assert bm25.search("退款")[0].chunk_id == "c1"
    reranked = LexicalReranker().rerank("退款政策", [b, a], top_k=2)
    assert reranked[0].chunk_id == "c1"


def test_incremental_version_and_query():
    from app.database.base import Base
    from app.database.session import get_engine
    from sqlalchemy.orm import sessionmaker
    import app.database.models  # noqa: F401

    engine = get_engine()
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        pipeline = RAGPipeline(Settings(QDRANT_IN_MEMORY=True), db=db)
        name = f"policy_{new_id('t')}.md"
        r1 = pipeline.ingest_text(name, "退款政策：签收后七天内可申请无理由退款。")
        r2 = pipeline.ingest_text(name, "退款政策：签收后七天内可申请无理由退款。")
        r3 = pipeline.ingest_text(name, "退款政策：签收后十五天内可申请质量问题退款。")
        assert r1["status"] == "indexed" and r1["version"] == 1
        assert r2["status"] == "unchanged" and r2["version"] == 1
        assert r3["version"] == 2
        assert pipeline.vector_store.count() == r3["chunks"]
        results = pipeline.retrieve("十五天内质量问题退款", top_k=3, strategy="hybrid_rerank")
        assert results and "十五天" in results[0].text
        context, citations = pipeline.build_context(results)
        assert "<untrusted_documents>" in context and len(citations) == len(results)


def test_ranking_metrics():
    assert dcg_at_k([1.0, 0.0, 1.0], 3) == pytest.approx(1 + 1 / math.log2(4))
    assert ndcg_at_k([1.0, 0.0, 0.0], 3) == pytest.approx(1.0)
    assert ndcg_at_k([0.0, 0.0, 0.0], 3) == 0.0
