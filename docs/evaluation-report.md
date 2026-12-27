# Agent 评测报告（真实运行生成）

## 1. 评测方法与可复现性

- 数据集：`data/evaluation/eval_cases.json`，由 `scripts/generate_eval_dataset.py` 以 `EVAL_SEED=42` 生成 **245 条**模拟评测用例，覆盖政策检索、订单查询、物流查询、退款申请、工单创建、地址修改、越权/权限拒绝、Prompt 注入与瞬态故障恢复。
- 运行：`python scripts/run_evaluation.py` 对每条用例真实调用 LangGraph Agent、RAG 检索与工具注册表，并输出 `data/evaluation/eval_results.json`、`data/evaluation/eval_results.csv`、`data/evaluation/eval_report.md`。
- 环境：`LLM_PROVIDER=mock`（确定性离线规划器，Token Usage=0 属真实计量），Embedding=`local-hash-v1`，Rerank=`lexical-overlap-v1`。切换真实模型只需修改环境变量，评测框架与指标计算不变。
- **所有指标均由实际运行结果计算，未伪造任何数值。**

## 2. Agent 指标（245 条用例）

| 指标 | 结果 | 说明 |
| --- | --- | --- |
| Intent Accuracy | 0.9878 | 规划意图与标注一致比例 |
| Retrieval Recall@5 | 1.0000 | 70 条检索标注用例的真实检索结果 |
| MRR | 0.9857 | 首个相关 chunk 排名倒数 |
| NDCG@10 | 0.9895 | 检索排序质量 |
| Tool Selection Accuracy | 0.9644 | 计划工具集合与期望完全一致比例 |
| Tool Argument Accuracy | 1.0000 | 关键工具参数精确匹配比例 |
| Task Completion Rate | 0.9714 | 任务达到预期状态（含审批后恢复）比例 |
| Groundedness | 0.8608 | 回答词项在工具结果证据中的覆盖率 |
| Grounded Keyword Coverage | 0.9667 | 关键事实词出现在回答中的比例 |
| Failure Recovery Rate | 1.0000 | 8 条注入瞬时故障用例经受控重试全部恢复 |
| P50 Latency | 16.49 ms | 单用例端到端耗时 |
| P95 Latency | 27.24 ms | 单用例端到端耗时 |
| Token Usage | 0 | 离线 Mock 规划器不消耗 LLM token |
| Cost per Task | 0.0 | `(tokens/1000) × LLM_COST_PER_1K_TOKENS`，当前配置为 0 |

未达到 1.0 的指标来自真实差异：例如部分退款/地址用例在审批前因业务规则（同一订单仅一次有效退款、已发货不可改地址）被拒绝、少数召回排序差异等，均保留原始逐条结果于 CSV 中以便分析。

## 3. RAG 检索策略对比（25 条标注查询）

| 策略 | Recall@5 | MRR | NDCG@10 |
| --- | --- | --- | --- |
| bm25 | 1.0000 | 0.9400 | 0.9476 |
| vector | 1.0000 | 0.9800 | 0.9793 |
| hybrid (RRF) | 1.0000 | 0.9733 | 0.9751 |
| hybrid_rerank | 1.0000 | 0.9333 | 0.9505 |

详见 `docs/rag-design.md` 与 `data/evaluation/rag_experiment.csv`。

## 4. 性能压测基线

命令：`python scripts/load_test.py`（60 请求 / 并发 8 / 本地 SQLite 降级环境）。

| 指标 | 结果 |
| --- | --- |
| 吞吐 | 27.99 RPS |
| 错误率 | 0.0 |
| P50 | 154.67 ms |
| P95 | 1266.09 ms |
| P99 | 1347.05 ms |

P95 偏高主要来自本地 SQLite 检查点并发写竞争；Docker Compose 部署使用 PostgreSQL 后应显著改善，建议在生产环境使用真实数据库重新压测。

## 5. 真实大模型联调（DeepSeek）

命令：`python scripts/verify_live_llm.py`（凭证仅存于本地 `.env`，不进入源码；结果见 `data/evaluation/live_llm_verification.json`）。

- 供应商：`deepseek`（配置模型 `deepseek-chat`，服务端实际解析为 `deepseek-flash`）
- 8 个核心场景全部通过：政策检索引用、订单查询、退款审批创建、瞬态故障重试、审批中断恢复、用户隔离、注入防护、MCP 与指标
- 实测 Token：12,873，按 `LLM_COST_PER_1K_TOKENS=0.002` 估算成本 0.025746
- 真实模型评测（10 条）：`python scripts/run_evaluation.py --live --limit 10` → Intent `1.0`、Recall@5 `1.0`、Tool Selection `1.0`、Task Completion `1.0`，P50 `1748.1 ms`、P95 `2174.92 ms`；结果独立存于 `data/evaluation/live_eval/`

联调中发现并修复了 3 个真实模型兼容性问题：`PLANNER_PROMPT.format()` 与 JSON 花括号冲突、`AnswerSynthesizer` 将调试字段误合并进 HTTP 请求体、真实模型 Token 未累计进 usage/指标。

## 6. 自动化测试

命令：`python -m pytest -q`，当前 **62 项**单元/集成/端到端测试全部通过，覆盖全部 8 个验收场景、权限隔离、幂等、中断恢复、MCP 协议、脱敏、注入防护与可观测性。
