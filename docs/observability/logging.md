# Logging Convention

Status: Proposal (TA-010). Cross-references TA-002 observability-metadata contract.

## Goals

- One JSON shape across all services.
- Logs are joinable to traces (`trace_id`, `span_id`) and to the conversation store (`conversation_id`, `turn_id`).
- Raw user text does not leak into logs.
- High-cardinality identifiers (e.g., `user_id`) appear only when consent + authorization rules allow.

## Transport

- All services emit logs to stdout as one JSON object per line.
- An OpenTelemetry Collector sidecar / agent ships them to the chosen log backend.
- No application-side log rotation; the platform handles it.

## Common envelope (all services)

Every log line MUST include:

| Field | Type | Notes |
|---|---|---|
| `timestamp` | RFC3339 string | UTC, microsecond precision. |
| `level` | enum | `DEBUG`, `INFO`, `WARN`, `ERROR`, `FATAL`. |
| `service` | string | `chat-widget`, `agent-api`, `travel-catalog`, `data-ingestion`. |
| `service_version` | string | Git SHA or release tag. |
| `env` | string | `local`, `dev`, `staging`, `prod`. |
| `message` | string | Short, low-cardinality, NO user text. |
| `event` | string | Stable event name, e.g. `llm.call.completed`, `mcp.tool.invoked`, `sse.stream.opened`. |
| `request_id` | string | Per-HTTP-request, propagated via `X-Request-Id`. |
| `trace_id` | string | OTel trace id (hex). |
| `span_id` | string | OTel span id (hex). |

## Conversation correlation fields

Required on every log line emitted while handling a conversation turn:

| Field | Type | Source |
|---|---|---|
| `conversation_id` | UUID | Created by Agent API on first message; echoed by Widget; passed to Catalog over MCP. |
| `turn_id` | UUID | One per user turn. |
| `tool_call_id` | UUID | Present on MCP-tool-call-related logs only. |
| `llm_call_id` | UUID | Present on LLM-call-related logs only. |

These four fields are the contract surface that TA-002 must standardize. If TA-002 changes a name, this file must be updated in lockstep.

## Identity fields (consent-gated)

`user_id` and `session_id` are PII-adjacent. They appear in logs ONLY when:

- The auth context resolves to an authenticated user, AND
- The user has accepted the conversation-storage consent (see ADR-0001 open question on consent workflow).

Otherwise the log carries an `anonymous_session_id` (hashed, rotated daily) instead.

## LLM-specific fields (event=`llm.call.*`)

| Field | Type | Notes |
|---|---|---|
| `llm.provider` | string | e.g. `openai`, `anthropic`. |
| `llm.model` | string | e.g. `gpt-4o-mini`, `claude-haiku-4`. |
| `llm.purpose` | enum | `chat`, `extraction`, `rag_answer`, `summarization`, `sentiment`, `translation`. |
| `llm.tokens.prompt` | int | |
| `llm.tokens.completion` | int | |
| `llm.tokens.cached` | int | Provider-reported cached prompt tokens, if any. |
| `llm.latency_ms` | int | Wall-clock. |
| `llm.cost_usd_estimate` | decimal | Computed locally from a model price table; not authoritative. |
| `llm.finish_reason` | string | `stop`, `length`, `tool_use`, `content_filter`, `error`. |
| `llm.error_category` | string | Only on errors. See `metrics.md`. |

## MCP tool-call fields (event=`mcp.tool.*`)

| Field | Type | Notes |
|---|---|---|
| `mcp.tool_name` | string | e.g. `catalog.search`, `catalog.quote`. |
| `mcp.authorized` | bool | Result of Catalog-side authorization check. |
| `mcp.latency_ms` | int | |
| `mcp.result_count` | int | Where meaningful. |
| `mcp.error_category` | string | `auth_denied`, `validation`, `provider_unavailable`, `timeout`, `internal`, `not_found`. |

## RAG fields (event=`rag.*`)

| Field | Type | Notes |
|---|---|---|
| `rag.collection` | string | Which corpus. |
| `rag.k` | int | Requested top-k. |
| `rag.hits` | int | Returned chunks. |
| `rag.top_score` | float | Best similarity score. |
| `rag.latency_ms` | int | |
| `rag.low_confidence` | bool | True if top_score < threshold (configurable). |

## Redaction rules

- **Never log:** raw user message content; raw LLM completions; raw RAG snippets; raw provider responses; email addresses, phone numbers, passport numbers, payment data.
- **May log:** lengths (`prompt_chars`, `completion_chars`), hashes (`prompt_sha256` truncated to 16 hex chars) for dedupe/debug, structured extracted fields by field name only (`extracted_fields: ["destination", "budget"]`).
- **Conversation text lives only in the conversation store**, which is consent-gated and has its own retention policy (see `slos-and-alerts.md` and ADR-0001 open questions).
- **Stack traces** are allowed on `ERROR`/`FATAL` and must be scanned for PII patterns by the logging sidecar before shipping.

## Sampling

- `INFO` and above: always shipped.
- `DEBUG`: shipped only in `local`/`dev`, or when a per-conversation debug flag is set (operator-only).
- High-volume `INFO` events (`sse.heartbeat`, `mcp.tool.list`) MAY be downsampled at the Collector with a documented sample rate.

## Retention (proposal, see open questions)

| Sensitivity | Example events | Proposed retention |
|---|---|---|
| Operational | HTTP, MCP, queue worker logs (no PII) | 30 days hot, 90 days cold. |
| LLM cost events | `llm.call.completed` | 13 months (covers month-over-month + YoY review). |
| Error / exception | `ERROR`, `FATAL`, exception capture | 90 days hot, 1 year cold. |
| Conversation store (separate system) | raw user/assistant text | TBD — depends on consent + legal review. |

## Service-specific notes

- **Chat Widget**: emits browser-side events to a thin `/telemetry` endpoint on Agent API; never logs raw user text. Carries `conversation_id` + `turn_id`.
- **Agent API**: owns creation of `conversation_id`, `turn_id`, `llm_call_id`. Source of truth for `llm.*` and `rag.*` events.
- **Travel Catalog**: source of truth for `mcp.*` events; also logs Django admin actions separately under `event=admin.*`.
- **Data Ingestion**: per-job logs with `job_id`, `job_type`, `provider`, `records_in`, `records_out`, `duration_ms`. No conversation correlation.
