# Why these McpToolCall examples are rejected

Schema: `json-schema/mcp_tool_call.json`.
Rule reference: README rule #6 — every tool call is auditable (`audit_id`, `auth`, `args_schema_ref`, `latency_ms`, `token_usage`, `cost_usd`).

| File | Violated rule |
| --- | --- |
| `missing_audit_id.json` | `audit_id` is `required`. Without it, end-to-end trace joins across Agent API ↔ Catalog logs are impossible. |
| `missing_auth.json` | `auth` is `required`. Every MCP call must carry the calling principal; missing principal blocks consent enforcement and per-customer rate-limiting. |
| `bad_status_enum.json` | `status` is constrained to `ToolCallStatus` enum. `"ok"` is outside the enum (valid: `succeeded | failed | timed_out | denied | rate_limited | partial`). |
| `auth_principal_missing_kind.json` | `AuthPrincipal.required` includes `principal_kind`. Customer-scoped vs. service-scoped vs. agent-scoped calls have different consent + rate-limit policies; the kind must be explicit. |
