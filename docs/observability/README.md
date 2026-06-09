# Observability And Token Controls — Overview

Status: Design proposal (TA-010, wave 1). Docs only. No vendors locked. No code yet.

Owner of this folder: TA-010 (Observability And Cost Engineer).
Depends on: TA-001 (Repository Foundation), TA-002 (Shared Contracts And Schemas — specifically the observability-metadata contract).

## Purpose

Establish a uniform way for every Tour Agent component (Chat Widget, Agent API, Travel Catalog, Data Ingestion, MCP tool surface) to emit logs, metrics, and traces, and to enforce per-conversation/per-tool LLM token budgets. Designs here are technology-agnostic where possible; vendor picks are proposed, not locked.

## Services in scope (per ADR-0001)

- **Chat Widget** — TypeScript/React, SSE + REST client.
- **Agent API** — Python/FastAPI, LangGraph orchestration, calls LLM provider, calls Catalog over MCP.
- **Travel Catalog** — Python/Django, owns travel data + MCP tool surface (search, retrieve, price freshness, quote, handoff).
- **Data Ingestion** — Python/Celery workers + scheduled jobs, brokered by RabbitMQ.
- **Datastores** — Postgres (durable), Redis (short-lived), RabbitMQ (queues).

## Principles

1. **Three pillars, one correlation id.** Every log line, metric exemplar, and trace span on a given user turn must be joinable by `conversation_id` and `turn_id`.
2. **Structured by default.** No free-text logs in production paths. JSON only. Schema is shared via TA-002.
3. **Privacy is a first-class signal.** Raw user text is PII. It does not appear in logs by default — only in the dedicated, consent-gated conversation store.
4. **Token cost is a product safety signal.** Treated like latency or error rate, not as a finance-only afterthought (see `cost-controls.md`).
5. **Trace the LLM, not just the HTTP.** LLM calls, tool calls, and RAG retrieval are first-class spans with model/tokens/cost attributes.
6. **Propose, don't lock vendors.** Each pick below is a candidate; `open-questions.md` tracks final decisions.

## Proposed stack (candidates, not decisions)

| Concern | Proposed candidate | Alternative | Rationale |
|---|---|---|---|
| Instrumentation SDK | OpenTelemetry SDK (Python, JS) | Vendor-specific agents | Vendor-neutral; one model for logs/metrics/traces. |
| Metrics backend | Prometheus-compatible (AWS Managed Prometheus, Grafana Cloud, or self-hosted) | CloudWatch Metrics | Prom data model fits RED/USE + high-cardinality LLM labels; CloudWatch is fallback if AWS-native is mandated. |
| Log shipper | OpenTelemetry Collector → log backend | Fluent Bit + CloudWatch Logs | OTel Collector gives one pipeline for all three pillars. |
| Log backend | Loki, OpenSearch, or CloudWatch Logs | Vendor SaaS (Datadog/New Relic) | Cost-driven; revisit when retention rules are set. |
| Trace backend | Tempo, Jaeger, or vendor SaaS | X-Ray | Need OTel-native ingest and ability to filter by `conversation_id`. |
| Dashboards | Grafana | CloudWatch dashboards | Common surface across metrics + logs + traces. |
| Exception capture | Sentry (or equivalent) | Just structured ERROR logs | Grouping and release-tagging is hard to replicate from logs alone. |
| Cost ledger | Postgres table owned by Agent API (`llm_usage_event`) | Push to metrics only | Need exact, queryable, auditable per-conversation cost; metrics alone lose granularity. |
| Alerting | Alertmanager or vendor equivalent | CloudWatch Alarms | Routing rules + dedupe + ownership labels needed. |

## Cross-references

- `logging.md` — JSON log schema and required correlation fields.
- `metrics.md` — RED/USE + LLM-specific catalogue.
- `tracing.md` — span model and propagation across Widget → Agent API → MCP → Catalog.
- `cost-controls.md` — token budgets and enforcement.
- `slos-and-alerts.md` — initial SLOs and alert routing.
- `open-questions.md` — vendor, retention, ownership decisions still open.

## Out of scope for TA-010 wave 1

- Final vendor selection.
- Dashboard JSON / Grafana provisioning.
- Runbooks per alert (will follow once SLOs are accepted).
- SIEM / security audit pipeline (TA-011).
