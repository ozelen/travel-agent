# Metrics Catalogue

Status: Proposal (TA-010). Names follow Prometheus conventions (`snake_case`, base unit suffix).

## Modeling approach

- **HTTP / MCP request paths:** RED (Rate, Errors, Duration).
- **Workers / queues / connection pools / cache:** USE (Utilization, Saturation, Errors).
- **LLM and RAG paths:** dedicated metrics for tokens, cost, hit rate, confidence — RED alone is insufficient.

## Common label discipline

- Keep label cardinality bounded. `user_id` and `conversation_id` are NEVER metric labels — they go on log lines and trace attributes.
- Standard labels available across most metrics: `service`, `env`, `route`/`endpoint`, `method`, `status_class` (`2xx`/`4xx`/`5xx`).
- For LLM metrics: `provider`, `model`, `purpose`, `route` (the calling graph node), `cache_hit` (bool string).
- For MCP metrics: `tool_name`, `authorized`, `error_category`.

## HTTP / SSE (Chat Widget ↔ Agent API; Catalog admin)

| Name | Type | Labels | Source | Purpose |
|---|---|---|---|---|
| `http_requests_total` | counter | `service`, `route`, `method`, `status_class` | Agent API, Catalog | Request rate. |
| `http_request_duration_seconds` | histogram | `service`, `route`, `method` | Agent API, Catalog | P50/P95/P99 latency. |
| `http_request_errors_total` | counter | `service`, `route`, `error_category` | Agent API, Catalog | Errors broken down. |
| `sse_streams_active` | gauge | `service` | Agent API | Currently open SSE streams. |
| `sse_stream_duration_seconds` | histogram | `service`, `close_reason` | Agent API | How long streams live. |
| `sse_stream_errors_total` | counter | `service`, `error_category` | Agent API | Stream failures. |
| `sse_first_token_seconds` | histogram | `service`, `model` | Agent API | First-token latency (QA scenario). |

## MCP tool surface (Agent API client + Catalog server)

| Name | Type | Labels | Source | Purpose |
|---|---|---|---|---|
| `mcp_tool_calls_total` | counter | `tool_name`, `authorized`, `status` | both | Call rate by tool. |
| `mcp_tool_call_duration_seconds` | histogram | `tool_name` | both | P50/P95/P99. |
| `mcp_tool_call_errors_total` | counter | `tool_name`, `error_category` | both | Errors by category. |
| `mcp_tool_result_count` | histogram | `tool_name` | Catalog | Result-size distribution (e.g., search hits). |
| `mcp_tool_authz_denied_total` | counter | `tool_name`, `reason` | Catalog | Authorization denials. |

## LLM (Agent API)

| Name | Type | Labels | Source | Purpose |
|---|---|---|---|---|
| `llm_calls_total` | counter | `provider`, `model`, `purpose`, `status` | Agent API | Call rate. |
| `llm_call_duration_seconds` | histogram | `provider`, `model`, `purpose` | Agent API | P50/P95/P99. |
| `llm_tokens_total` | counter | `provider`, `model`, `purpose`, `kind` (`prompt`/`completion`/`cached`) | Agent API | Token usage. |
| `llm_cost_usd_total` | counter | `provider`, `model`, `purpose` | Agent API | Estimated spend. |
| `llm_call_errors_total` | counter | `provider`, `model`, `error_category` | Agent API | Errors (rate-limit, timeout, content_filter, provider_5xx, schema_violation). |
| `llm_context_window_utilization_ratio` | histogram | `model`, `purpose` | Agent API | Prompt size / model limit, for context-trim alerting. |
| `llm_budget_actions_total` | counter | `action` (`warn`/`fallback`/`cutoff`), `scope` (`conversation`/`tool`/`global`) | Agent API | How often budget controls fire. |

## RAG (Agent API)

| Name | Type | Labels | Source | Purpose |
|---|---|---|---|---|
| `rag_retrievals_total` | counter | `collection`, `status` | Agent API | Retrieval rate. |
| `rag_retrieval_duration_seconds` | histogram | `collection` | Agent API | P50/P95/P99. |
| `rag_hits_per_retrieval` | histogram | `collection` | Agent API | Returned chunks distribution. |
| `rag_top_score` | histogram | `collection` | Agent API | Best similarity score per call. |
| `rag_low_confidence_total` | counter | `collection` | Agent API | Below threshold → for tuning + alerts. |

## Conversation-level (Agent API)

| Name | Type | Labels | Notes |
|---|---|---|---|
| `conversation_turns_total` | counter | `route_outcome` (`continued`, `handoff`, `abandoned`) | Per turn. |
| `conversation_cost_usd` | histogram | — | Cost per conversation distribution (no per-user labels). |
| `conversation_tokens_total` | histogram | `kind` | Tokens per conversation distribution. |
| `conversation_duration_seconds` | histogram | — | Wall-clock from first to last turn. |

## Queue / worker (Data Ingestion)

| Name | Type | Labels | Notes |
|---|---|---|---|
| `celery_task_started_total` | counter | `task`, `queue` | |
| `celery_task_completed_total` | counter | `task`, `queue`, `status` | |
| `celery_task_duration_seconds` | histogram | `task`, `queue` | |
| `rabbitmq_queue_depth` | gauge | `queue` | USE: saturation. |
| `rabbitmq_consumers` | gauge | `queue` | USE: utilization. |
| `catalog_freshness_seconds` | gauge | `provider`, `entity` (`hotel`/`flight`) | Age of newest ingested record. |

## Datastore / cache (USE)

| Name | Type | Labels | Notes |
|---|---|---|---|
| `pg_connections_in_use` | gauge | `service`, `pool` | |
| `pg_connection_wait_seconds` | histogram | `service`, `pool` | Saturation. |
| `pg_query_errors_total` | counter | `service`, `error_class` | |
| `redis_ops_total` | counter | `service`, `op`, `status` | |
| `redis_hit_ratio` | gauge | `service`, `keyspace` | |

## Exception capture

Exception grouping lives in Sentry (or equivalent), not in metrics. Metric mirror:

| Name | Type | Labels |
|---|---|---|
| `exceptions_captured_total` | counter | `service`, `type`, `severity` |

## Naming and unit rules

- Counters end in `_total`.
- Durations are seconds (`_seconds`), histograms not summaries.
- Bytes use `_bytes`. Tokens use `_total` (dimensionless count).
- USD uses `_usd_total` or `_usd`.
- One metric per concept; do not duplicate as both gauge and counter.

## What stays OUT of metrics

- Per-user / per-conversation labels (use logs + traces).
- Raw text fields, prompt hashes, IP addresses.
- Free-text error messages — use `error_category` enum instead.
