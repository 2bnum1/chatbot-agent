# Agent 离线评测报告（真实运行生成）

- 生成时间：2026-12-27T15:22:05.157897+00:00
- 评测用例数：245（seed=42，模拟数据）
- 模型供应商：mock / mock-agent-v1
- 说明：所有指标由真实系统运行计算；模拟数据/离线确定性模式，非伪造结果

## Agent 指标

| 指标 | 结果 |
| --- | --- |
| seed | 42 |
| case_count | 245 |
| Intent Accuracy | 0.9878 |
| Retrieval Recall@5 | 1.0 |
| MRR | 0.9857 |
| NDCG@10 | 0.9895 |
| Tool Selection Accuracy | 0.9644 |
| Tool Argument Accuracy | 1.0 |
| Task Completion Rate | 0.9714 |
| Groundedness | 0.8608 |
| Grounded Keyword Coverage | 0.9667 |
| Failure Recovery Rate | 1.0 |
| P50 Latency (ms) | 16.66 |
| P95 Latency (ms) | 26.79 |
| Token Usage | 0 |
| Cost per Task | 0.0 |
| cost_per_1k_tokens_config | 0.002 |
| approvals_triggered | 43 |
| evaluation_retrieval_cases | 70 |
| evaluation_recovery_cases | 8 |

## RAG 检索策略对比（真实检索计算）

| 策略 | Recall@5 | MRR | NDCG@10 |
| --- | --- | --- | --- |
| bm25 | 1.0 | 0.94 | 0.9476 |
| vector | 1.0 | 0.98 | 0.9793 |
| hybrid | 1.0 | 0.9733 | 0.9751 |
| hybrid_rerank | 1.0 | 0.9333 | 0.9505 |
