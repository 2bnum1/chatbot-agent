# Agent 离线评测报告（真实运行生成）

- 生成时间：2026-12-27T15:22:25.783710+00:00
- 评测用例数：10（seed=42，模拟数据）
- 模型供应商：deepseek / deepseek-chat
- 说明：所有指标由真实系统运行计算；使用真实大模型供应商与模拟业务数据，非伪造结果

## Agent 指标

| 指标 | 结果 |
| --- | --- |
| seed | 42 |
| case_count | 10 |
| Intent Accuracy | 1.0 |
| Retrieval Recall@5 | 1.0 |
| MRR | 1.0 |
| NDCG@10 | 1.0 |
| Tool Selection Accuracy | 1.0 |
| Task Completion Rate | 1.0 |
| Groundedness | 0.8696 |
| Grounded Keyword Coverage | 1.0 |
| P50 Latency (ms) | 1748.1 |
| P95 Latency (ms) | 2174.92 |
| Token Usage | 21477 |
| Cost per Task | 0.004295 |
| cost_per_1k_tokens_config | 0.002 |
| approvals_triggered | 0 |
| evaluation_retrieval_cases | 10 |
| evaluation_recovery_cases | 0 |

## RAG 检索策略对比（真实检索计算）

| 策略 | Recall@5 | MRR | NDCG@10 |
| --- | --- | --- | --- |
| bm25 | 1.0 | 0.94 | 0.9476 |
| vector | 1.0 | 0.98 | 0.9793 |
| hybrid | 1.0 | 0.9733 | 0.9751 |
| hybrid_rerank | 1.0 | 0.9333 | 0.9505 |
