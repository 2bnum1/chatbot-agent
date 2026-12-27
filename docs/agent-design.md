# Agent 执行引擎设计

## 1. 状态机拓扑

```
guard (安全前置)
  ├─ blocked → synthesizer → END
  └─ ok → planner
            ├─ plan 为空 → synthesizer → END
            └─ executor
                 ├─ awaiting_approval → approval (interrupt) → executor / synthesizer
                 ├─ retry → executor
                 └─ 下一步 / synthesizer → END
```

- `guard`：在任何规划之前检测 Prompt Injection 与越权指令；命中则直接终止，不进入规划与工具调用
- `planner`：加载用户隔离的短期/长期记忆上下文，输出结构化 `Plan`（intent + steps）；真实模型使用 `response_format=json_object` 并严格校验工具名与 JSON Schema，Mock 模式使用确定性规则规划
- `executor`：按 `current_step` 逐步骤调用 `ToolRegistry.dispatch`，对 RAG 类结果执行不可信文档清洗；记录 `tool_results`、`steps`、`usage`
- `approval`：调用 LangGraph `interrupt()` 挂起，持久化 Checkpoint；通过 REST 审批接口 `Command(resume=...)` 恢复
- `synthesizer`：仅依据已验证的工具结果生成带引用的回答，并更新短期记忆摘要

## 2. 状态定义

`AgentState` 包含：`session_id`、`user_id`、`trace_id`、`messages`（`add_messages` reducer）、`intent`、`plan`、`current_step`、`tool_results`、`citations`、`retries`、`last_error`、`pending_approval`、`approval_decision`、`status`、`final_answer`、`usage`、`steps`、`metadata`。

## 3. 可靠性机制

| 机制 | 实现 |
| --- | --- |
| 异常重试 | 工具注册表内对 `TIMEOUT`/`TOOL_EXECUTION_ERROR` 做有界指数退避重试；图级对未恢复的瞬时错误再重试 |
| 超时控制 | `ThreadPoolExecutor` + `future.result(timeout=spec.timeout_seconds)`；模型侧 `LLM_TIMEOUT` |
| 中断恢复 | LangGraph Checkpoint（SQLite/PostgreSQL）；服务重启后按 `thread_id=user_id:session_id` 恢复 |
| 幂等防重 | `idempotency_key = sha256(user_id, tool, canonical_args)`，成功调用落库，重复请求直接重放 |
| 任务状态管理 | `TaskRun` 表保存 status/intent/plan/final_answer/usage；`ToolCallLog` 保存每次调用与失败重试记录 |
| 多轮会话 | `messages` reducer + Checkpoint thread_id + 数据库 `Conversation/Message` + 短期记忆压缩 |

## 4. 为什么不是固定 if-else 对话

`Planner` 根据当前注册的 OpenAI Schema 工具列表生成任务计划（`steps` 列表），`Executor` 按计划动态调度工具；新增工具或切换真实 LLM 规划器时无需改动对话流程。确定性规划器仅用于无 API Key 的离线复现，生产可通过 `LLM_PROVIDER` 切换为真实模型规划。
