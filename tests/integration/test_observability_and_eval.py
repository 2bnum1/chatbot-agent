"""Phase 08 可观测性与离线评测框架测试。"""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.evaluation.runner import run_evaluation
from app.main import create_app


def test_prometheus_metrics_endpoint():
    client = TestClient(create_app())
    resp = client.post("/api/v1/chat", json={"message": "七天无理由退款条件", "session_id": "metrics_sess_1"}, headers={"X-User-Id": "u_alice"})
    assert resp.status_code == 200
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "eap_agent_runs_total" in metrics.text
    assert "eap_tool_calls_total" in metrics.text
    assert "eap_agent_latency_seconds" in metrics.text


def test_evaluation_runner_computes_real_metrics(tmp_path):
    cases = json.loads(open("data/evaluation/eval_cases.json", encoding="utf-8").read())["cases"]
    subset = cases[:12]
    summary = run_evaluation(subset, out_dir=tmp_path)
    assert summary["case_count"] == len(subset)
    assert 0 <= summary["Intent Accuracy"] <= 1
    assert 0 <= summary["Retrieval Recall@5"] <= 1
    assert 0 <= summary["Tool Selection Accuracy"] <= 1
    assert summary["P50 Latency (ms)"] > 0
    assert summary["P95 Latency (ms)"] >= summary["P50 Latency (ms)"]
    assert summary["Token Usage"] >= 0
    assert summary["Cost per Task"] >= 0
