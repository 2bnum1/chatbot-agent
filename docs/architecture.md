# 架构设计

## 1. 系统定位

Enterprise-Agent-Platform 是面向模拟企业售后客服场景的智能业务 Agent 平台。全流程为：

```
用户提出需求 → 意图理解 → 任务规划 → RAG 检索 → 选择工具 → 参数校验
→ 权限检查 → 人工审批（敏感操作）→ 执行业务操作 → 结果验证
→ 保存任务记录 → 返回带引用结果
```

**所有订单、物流、退款、工单、地址、知识库与评测数据均为明确标注的模拟数据（Mock）**，不连接任何真实企业系统。

## 2. 总体架构图

```mermaid
flowchart TB
  FE[Frontend Demo / REST API] --> API[FastAPI 路由层]
  API --> SEC[安全层：身份认证 / 权限隔离 / 脱敏 / 审计 / 审批]
  API --> G[LangGraph Agent 状态机]
  G --> P[Planner 规划器]
  G --> E[Executor 执行器 + 受控重试]
  G --> HITL[Human-in-the-Loop interrupt / Checkpoint]
  P --> LLM[LLM 统一适配层 OpenAI-compatible / Mock]
  P --> MEM[Memory 短期/长期记忆]
  E --> REG[ToolRegistry：Schema/权限/幂等/超时/日志]
  REG --> T[Mock 业务工具 ×6 + RAG 检索工具]
  REG --> MCP[MCP Client → stdio → MCP Server]
  T --> RAG[RAG Pipeline：解析/切分/Embedding/Qdrant/BM25/RRF/Rerank]
  API --> OBS[OpenTelemetry / Prometheus / 结构化日志]
  G --> DB[(PostgreSQL / SQLite)]
  MEM --> CACHE[(Redis / 内存缓存)]
  RAG --> VEC[(Qdrant / 内存向量库)]
```

## 3. 模块分层

| 目录 | 职责 | 关键文件 |
| --- | --- | --- |
| `app/agent/` | LangGraph 状态机、规划、执行、合成、检查点 | `graph.py`, `planner.py`, `executor.py`, `synthesizer.py`, `checkpoint.py` |
| `app/llm/` | 模型统一适配层与供应商差异归一化 | `adapter.py`, `providers.py`, `mock.py`, `base.py` |
| `app/rag/` | 文档解析、切分、向量化、混合检索、Rerank、实验 | `pipeline.py`, `parser.py`, `chunking.py`, `embedding.py`, `vector_store.py`, `bm25.py`, `hybrid.py` |
| `app/tools/` | 工具抽象、治理注册表、6 个 Mock 业务工具 | `base.py`, `registry.py`, `business.py`, `mock_data.py` |
| `app/mcp/` | MCP Server 与 MCP Client（stdio 协议） | `server.py`, `client.py` |
| `app/memory/` | 短期/长期记忆、上下文压缩、用户隔离 | `manager.py` |
| `app/security/` | 认证、权限、审批、注入防护、脱敏 | `auth.py`, `approval.py`, `guard.py`, `redaction.py` |
| `app/evaluation/` | 可复现离线评测框架 | `runner.py` |
| `app/database/` | SQLAlchemy 2.x 模型、Repository、迁移 | `models.py`, `repository.py`, `session.py`, `migrations/` |
| `app/observability/` | Prometheus 指标与 OpenTelemetry 追踪 | `metrics.py`, `tracing.py` |
| `app/api/` | FastAPI 路由与依赖注入 | `routes/*.py`, `deps.py` |

## 4. 模型统一适配层

所有模型调用经 `LLMClient` → `LLMProvider` 抽象完成，业务代码零供应商硬编码：

- `LLM_PROVIDER` 决定 `ProviderProfile`（默认 base_url、认证头、能力开关）
- `OpenAICompatibleProvider` 归一化：content 字符串/块列表、tool_calls 参数字符串/字典、usage 字段别名、Azure `api-key` 头、供应商额外头/请求体补丁、超时与指数退避重试
- 无 API Key 或 `LLM_PROVIDER=mock` 时使用确定性 `MockLLMProvider`，保证离线可复现

## 5. 运行环境与降级策略

本地无 Docker / PostgreSQL / Redis / Qdrant 时，非生产环境自动降级：

| 组件 | 生产（Docker Compose） | 本地降级 |
| --- | --- | --- |
| 业务库 | PostgreSQL 16 | SQLite 文件 |
| Checkpoint | LangGraph PostgresSaver | SqliteSaver / InMemorySaver |
| 缓存 | Redis 7 | 带 TTL 的内存缓存 |
| 向量库 | Qdrant 服务 | Qdrant 内存模式 / NumPy 向量库 |

生产环境（`ENV=production`）禁止降级，缺失外部服务时直接失败。
