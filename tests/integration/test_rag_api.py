"""Phase 03 RAG API 与离线策略对比实验。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.rag.pipeline import evaluate_strategies, get_rag_pipeline


def test_rag_api_query_and_citations():
    client = TestClient(create_app())
    resp = client.post("/api/v1/rag/query", json={"query": "七天无理由退款的条件是什么？", "top_k": 5})
    assert resp.status_code == 200
    body = resp.json()
    assert body["results"]
    assert body["citations"][0]["doc_name"].endswith(".md")
    assert "untrusted_documents" in body["context"]
    docs = client.get("/api/v1/rag/documents").json()
    assert len(docs) >= 5


def test_retrieval_strategy_experiment_runs_real_metrics():
    pipeline = get_rag_pipeline()
    chunks = pipeline.vector_store.all_hits()
    refund_chunk = next(h for h in chunks if "七天无理由" in h.text)
    logistics_chunk = next(h for h in chunks if "标准快递" in h.text)
    dataset = [
        {"query": "七天无理由退款条件", "relevant_chunk_ids": [refund_chunk.chunk_id]},
        {"query": "标准快递配送时效", "relevant_chunk_ids": [logistics_chunk.chunk_id]},
    ]
    report = evaluate_strategies(pipeline, dataset)
    assert len(report["strategies"]) == 4
    for metrics in report["strategies"].values():
        assert 0 <= metrics["Recall@5"] <= 1
        assert 0 <= metrics["MRR"] <= 1
        assert 0 <= metrics["NDCG@10"] <= 1
