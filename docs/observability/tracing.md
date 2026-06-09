# Tracing

Status: Proposal (TA-010). Standard: OpenTelemetry. Backend: TBD (see `open-questions.md`).

## Goals

- A single trace covers a full user turn: **Widget → Agent API → (LLM provider, RAG, Catalog MCP) → Travel Catalog → (Postgres, provider)**.
- `conversation_id` and `turn_id` are queryable on every span.
- LLM calls and MCP tool calls are first-class spans with model/tokens/cost attributes.
- Async work (Celery jobs) gets its own trace, optionally linked via span links to the conversation trace that triggered it.

## Propagation

- **HTTP / SSE**: W3C Trace Context (`traceparent`, `tracestate`) plus a custom `baggage` entry carrying `conversation_id` and `turn_id`.
- **MCP**: trace context is injected into the MCP request envelope under a reserved metadata field (e.g., `_otel.context`). Catalog MCP server extracts it and continues the trace. TA-002 must reserve this field on the MCP envelope.
- **Celery / RabbitMQ**: trace context in message headers. Worker spans are linked, not nested (long-running, independent lifecycle).
- **Browser (Widget)**: short trace from user-click → first HTTP request. Propagates `traceparent` to Agent API. Browser-side spans are best-effort.

## Required span attributes (root span of each service hop)

| Attribute | Notes |
|---|---|
| `service.name` | `chat-widget`, `agent-api`, `travel-catalog`, `data-ingestion`. |
| `service.version` | Git SHA or release tag. |
| `deployment.environment` | `dev`/`staging`/`prod`. |
| `tour_agent.conversation_id` | UUID. |
| `tour_agent.turn_id` | UUID. |
| `tour_agent.user_authenticated` | bool. |

`user_id` is attached only when authenticated AND consent is in place (see `logging.md`).

## Span model per user turn

```
[browser] ui.user_send_message
  └─ [widget→api] HTTP POST /v1/messages         (SSE stream)
      └─ [agent-api] agent.turn                   ← root for the turn on the server
          ├─ agent.graph.node.intent_extract
          │   └─ llm.call (purpose=extraction)
          ├─ agent.graph.node.retrieve
          │   └─ rag.retrieve (collection=...)
          ├─ agent.graph.node.catalog_lookup
          │   └─ mcp.tool.call (tool=catalog.search)
          │       └─ [catalog] mcp.tool.handle (tool=catalog.search)
          │           ├─ authz.check
          │           ├─ db.query (postgres)
          │           └─ provider.call (optional)
          ├─ agent.graph.node.compose
          │   └─ llm.call (purpose=chat, streaming=true)
          └─ agent.graph.node.persist
              └─ db.write (conversation, llm_usage_event)
```

## Span types and key attributes

### `agent.turn` (root)
- `turn.input_chars` (no raw text), `turn.output_chars`, `turn.outcome` (`continued`/`handoff`/`error`).
- `turn.cost_usd_estimate` (sum of llm.call spans).
- `turn.tokens.prompt/completion/cached` (sums).

### `agent.graph.node.<name>`
- `graph.node` (string), `graph.state_size_bytes`, `graph.duration_ms`.

### `llm.call`
- `llm.provider`, `llm.model`, `llm.purpose`.
- `llm.tokens.prompt`, `llm.tokens.completion`, `llm.tokens.cached`.
- `llm.cost_usd_estimate`.
- `llm.finish_reason`, `llm.error_category` (on error).
- `llm.streaming` (bool), `llm.first_token_ms` (when streaming).

### `rag.retrieve`
- `rag.collection`, `rag.k`, `rag.hits`, `rag.top_score`, `rag.low_confidence`.

### `mcp.tool.call` (client side, Agent API) and `mcp.tool.handle` (server side, Catalog)
- `mcp.tool_name`, `mcp.authorized`, `mcp.result_count`, `mcp.error_category`.
- Linked by trace context, not span-parent across the wire — so both record full duration on their own side.

### `db.query` / `db.write`
- `db.system` (`postgresql`), `db.operation`, `db.statement_hash` (NOT raw SQL with values).

### `provider.call` (Catalog → external travel provider)
- `provider.name`, `provider.endpoint`, `provider.status_code`, `provider.cached` (bool), `provider.retry_count`.

### `celery.task` (Data Ingestion)
- `celery.task_name`, `celery.queue`, `celery.attempt`, `celery.outcome`.

## Span events (timestamped markers)

Use OTel span events (not separate spans) for points-in-time:

- `llm.first_token` on streaming `llm.call`.
- `llm.budget_warn`, `llm.budget_fallback`, `llm.budget_cutoff` on `agent.turn`.
- `rag.threshold_miss` on `rag.retrieve`.
- `mcp.authz_denied` on `mcp.tool.handle`.

## Sampling

- **Head-based default**: 100% of traces in `dev`, 10% in `prod`.
- **Tail-based (if backend supports it)**: keep 100% of traces where any of:
  - `agent.turn.turn.outcome = "error"`,
  - any span has `error=true`,
  - `agent.turn.turn.cost_usd_estimate > $0.50` (tunable),
  - `sse_first_token_seconds > P99 budget`,
  - `llm.budget_action` event recorded.
- **Force-keep header**: `tour_agent.debug=true` baggage causes the Collector to retain the whole trace. Operator-only.

## Privacy in spans

- No raw user or model text in span attributes or events.
- Truncated hashes only (`*.text_sha256_prefix`) if absolutely needed.
- Authenticated user identifier follows the same consent gate as logs.

## Backend requirements

The chosen trace backend must support:
- Search by attribute (`tour_agent.conversation_id`, `tour_agent.turn_id`).
- Tail-based sampling OR sufficient retention to keep all traces.
- Link from a trace to corresponding log lines (shared `trace_id`).
- Cost-effective ingest at projected RPS (see `open-questions.md`).
