# API 接口文档

Base URL：`http://localhost:8000`，交互式文档：`/docs`，OpenAPI JSON：`/openapi.json`，Prometheus：`/metrics`，前端 Demo：`/`。

开发模式默认身份 `u_demo`，可通过 `X-User-Id` 指定模拟用户；`API_AUTH_ENABLED=true` 时必须提供 `X-API-Key`（模拟用户见 `data/mock_database/users.json`）。

## 系统

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 健康检查 |
| GET | `/ready` | 就绪状态与模型供应商 |
| GET | `/info` | 版本、环境、数据库方言、缓存后端 |
| GET | `/metrics` | Prometheus 指标 |

## 对话与任务

### POST `/api/v1/chat`
```json
{ "message": "我要申请退款 ORD-1001，金额 299 元", "session_id": "sess_demo", "user_id": "u_alice" }
```
响应：
```json
{
  "session_id": "sess_demo", "run_id": "run_...", "status": "awaiting_approval",
  "intent": "create_refund", "steps": ["guard:ok", "planner:create_refund", "tool:query_order", "tool:query_refund_policy", "approval_required:create_refund"],
  "citations": [], "pending_approval": {"approval_id": "appr_...", "tool": "create_refund", "arguments": {...}},
  "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
}
```

### GET `/api/v1/conversations`
### GET `/api/v1/conversations/{session_id}/messages`
### GET `/api/v1/task-runs` / `GET /api/v1/task-runs/{run_id}`
### GET `/api/v1/audit-logs` / `GET /api/v1/tool-logs`

## 审批（Human-in-the-Loop）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/approvals/pending` | 当前用户待审批列表 |
| POST | `/api/v1/approvals/{approval_id}/decide` | `{"decision": "approved" \| "rejected"}`，一次性决策并恢复中断任务 |

## RAG 知识检索

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/rag/query` | `{"query": "...", "top_k": 5, "strategy": "hybrid_rerank"}`；策略可选 `bm25`/`vector`/`hybrid`/`hybrid_rerank` |
| GET | `/api/v1/rag/documents` | 文档版本与 chunk 数 |
| POST | `/api/v1/rag/documents/ingest-text` | 增量入库文本（按内容哈希自动版本管理） |

## 工具与 MCP

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/tools` | 业务工具目录与 JSON Schema |
| GET | `/api/v1/mcp/tools` | 通过真实 MCP 协议发现工具 |
| POST | `/api/v1/mcp/call` | `{"tool": "query_order", "arguments": {"order_id": "ORD-1001"}}` |

## 用户记忆

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/memories` | 当前用户记忆列表 |
| POST | `/api/v1/memories` | `{"kind": "preference", "key": "language", "content": "偏好中文"}` |
| GET | `/api/v1/memories/search?q=...` | 记忆检索 |
| DELETE | `/api/v1/memories/{memory_id}` | 删除记忆（仅本人） |

## 错误码

| HTTP | code | 含义 |
| --- | --- | --- |
| 401 | `AUTHENTICATION_ERROR` | 缺少或无效凭证 |
| 403 | `AUTHORIZATION_ERROR` | 工具级权限不足 |
| 404 | `NOT_FOUND` | 会话/审批/订单不存在或不属于当前用户 |
| 422 | `VALIDATION_ERROR` | 参数 Schema 校验失败或审批已决策 |
| 428 | `APPROVAL_REQUIRED` | 敏感操作需要审批 |
| 502 | `LLM_PROVIDER_ERROR` | 模型供应商不可用 |
| 504 | `TIMEOUT` | 工具执行超时 |
