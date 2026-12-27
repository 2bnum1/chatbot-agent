# 安全设计

## 1. 设计原则

**Prompt 中的安全指令不是唯一防线**：所有身份认证、资源归属、权限控制、审批、幂等与审计均在业务代码与数据库层强制执行。

## 2. 分层防护

| 层次 | 机制 | 位置 |
| --- | --- | --- |
| API 认证 | `X-API-Key` / `Authorization: Bearer`；生产强制开启；开发模式支持 `X-User-Id` 模拟 | `app/security/auth.py` |
| 用户隔离 | 会话、消息、任务、工具日志、审批、审计、记忆、缓存键均带 `user_id` 条件 | `app/database/repository.py`, `app/core/cache.py` |
| 工具权限 | `ToolSpec.required_permission` 与 DB 用户 `permissions` 比对，无权直接拒绝并审计 | `app/tools/registry.py` |
| 资源归属 | 业务工具在读取/写入订单前校验 `order.user_id == context.user_id` | `app/tools/business.py`, `mock_data.py` |
| 敏感操作审批 | `create_refund` / `update_address` 标记 `sensitive=True`；未经 `approval_decision=approved` 拒绝执行；LangGraph `interrupt` 挂起，审批表一次性决策 | `app/security/approval.py`, `app/agent/graph.py` |
| Prompt Injection | 图入口 `guard` 前置拦截；文档内容包裹 `<untrusted_documents>` 并在合成前过滤指令性句子 | `app/security/guard.py` |
| 敏感信息脱敏 | 手机号、身份证、银行卡、邮箱在落库前统一脱敏 | `app/security/redaction.py` |
| 幂等防重 | `sha256(user_id, tool, canonical_args)` + 成功日志重放，防止重复退款/改地址 | `app/tools/registry.py` |
| 数据库事务 | SQLAlchemy Session 事务管理；审批决策带 `status=pending` 乐观校验，防重复决策 | `app/database/repository.py` |
| MCP 认证 | MCP Server 进程从环境变量校验 `MCP_USER_ID` + `MCP_API_KEY`，凭证不进入工具参数 | `app/mcp/server.py` |
| 审计 | 认证失败、权限拒绝、工具调用、审批请求/决策、记忆变更均写入 `audit_logs` | `app/database/repository.py` |

## 3. 威胁与对应测试

- 跨用户查询订单/会话/记忆 → `test_scenario6_user_isolation_in_business_tools`, `test_users_cannot_read_each_others_sessions`, `test_memory_isolation_update_delete_compression`
- u_bob 无退款权限 → `test_create_ticket_and_permission`, `test_mcp_auth_and_permission_and_approval`
- 恶意文档指令 → `test_malicious_document_instructions_are_neutralized`, `test_untrusted_document_injection_neutralized`
- 提示词越权/绕过审批 → `test_scenario7_injection_rejected`, `test_privilege_escalation_via_prompt_is_blocked`
- 重复执行写操作 → `test_create_refund_requires_approval_and_validates`, `test_scenario5_restart_recovery_without_duplicate_business_op`
