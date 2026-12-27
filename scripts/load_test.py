"""轻量性能压测：并发调用真实 FastAPI 应用，统计吞吐与延迟分位数。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from fastapi.testclient import TestClient

PAYLOADS = [
    {"message": "七天无理由退款的条件是什么？", "user_id": "u_alice"},
    {"message": "查询订单 ORD-1001 的详情", "user_id": "u_alice"},
    {"message": "查询订单 ORD-2001 的物流", "user_id": "u_bob"},
    {"message": "家电整机保修多久", "user_id": "u_demo"},
]


def main() -> None:
    parser = argparse.ArgumentParser(description="并发性能压测")
    parser.add_argument("--live", action="store_true", help="使用 .env 中的真实 LLM 供应商（会消耗 API 额度）")
    args = parser.parse_args()
    if not args.live:
        os.environ["LLM_PROVIDER"] = "mock"
        os.environ["LLM_API_KEY"] = ""
    from app.core.config import get_settings
    get_settings.cache_clear()
    from app.main import create_app

    client = TestClient(create_app())
    total = 60
    concurrency = 8

    def one(i: int) -> tuple[float, int]:
        payload = dict(PAYLOADS[i % len(PAYLOADS)])
        payload["session_id"] = f"load_{i}_{int(time.time() * 1000)}"
        started = time.perf_counter()
        resp = client.post("/api/v1/chat", json=payload)
        return (time.perf_counter() - started) * 1000, resp.status_code

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(one, range(total)))
    elapsed = time.perf_counter() - t0
    latencies = [r[0] for r in results]
    errors = sum(1 for _, code in results if code >= 400)
    report = {
        "requests": total,
        "concurrency": concurrency,
        "duration_seconds": round(elapsed, 3),
        "throughput_rps": round(total / elapsed, 2),
        "error_rate": round(errors / total, 4),
        "p50_ms": round(float(np.percentile(latencies, 50)), 2),
        "p95_ms": round(float(np.percentile(latencies, 95)), 2),
        "p99_ms": round(float(np.percentile(latencies, 99)), 2),
        "note": "真实并发压测结果；本地 SQLite/in-memory 降级环境，仅作基线参考",
    }
    out = Path(__file__).resolve().parents[1] / "data" / "evaluation" / "load_test.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
