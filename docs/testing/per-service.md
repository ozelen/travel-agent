# Per-Service Test Matrix

Every service exposes the same command surface. Command names are normative; underlying tool (pytest, vitest, playwright, etc.) is each service skeleton's call. These names align with the placeholders in the repo root README and what TA-001 will codify per service README.

## Command Surface (normative)

| Command | Purpose | Speed budget (per service, local) |
|---|---|---|
| `test:unit` | Fast in-process tests, no infra. | < 30s |
| `test:integration` | Real local infra (Postgres, Redis, RabbitMQ) within one service. | < 3 min |
| `test:contract` | Schema-snapshot and consumer/provider contract tests. | < 30s |
| `test:e2e` | Cross-service flows via `docker compose` or equivalent. | < 5 min for smoke; < 15 min for full |
| `test:eval` | Chatbot/RAG evaluation pack. | nightly only initially |
| `coverage` | Aggregate coverage report for that service. | < 2 min |

A workspace-level orchestrator (`make`, `task`, npm/poetry workspaces) is not yet chosen — see open question `Q-CI-1`.

`test:eval` is **agent-api only** in the primary sense, with a sub-task in `travel-catalog` for RAG retrieval scoring.

## Agent API (`agent-api/`)

Stack: Python, FastAPI, LangGraph, Pydantic.

| Command | What it covers | Owns / mocks |
|---|---|---|
| `test:unit` | Pydantic validators (`TripIntent`, `CustomerProfile`, `ConversationEvent`, `Summary`), LangGraph node behavior with mocked LLM client, token accounting math, SSE event serializers, idempotency-key derivation, prompt assembly. | Owns: domain logic, graph state, schemas. Mocks: LLM client, MCP client, Redis, Postgres. |
| `test:integration` | Real Postgres for conversation persistence, real Redis for session/idempotency/rate-limit, MCP client against a **fake MCP server** that returns recorded tool responses, SSE round-trip through the actual ASGI app, LangGraph node sequencing with mocked LLM. | Owns: persistence, transport. Mocks: LLM only. |
| `test:contract` | TA-002: snapshot Pydantic JSON schemas; assert backward compatibility against committed snapshots. TA-007: assert MCP tool **call shape** matches the schemas in `docs/contracts/`. Consumer-side. | Owns: consumer view of TA-002 + TA-007. |
| `test:e2e` | Drives the chat flow via SSE/REST from outside, with full Catalog/Ingestion stack and mocked LLM. Required scenarios in [README](./README.md#required-e2e-scenarios). | Mocks: LLM only. Catalog real, RAG fixed corpus. |
| `test:eval` | Golden conversations, extraction accuracy, refusal behavior, token-budget adherence, tool-use correctness. See [chatbot evaluation](./chatbot-evaluation.md). | LLM: real (gated by budget) or replayed. |
| `coverage` | Lines + branches; report path `agent-api/coverage/`. | — |

## Travel Catalog (`travel-catalog/`)

Stack: Python, Django, Django Admin, internal MCP server.

| Command | What it covers | Owns / mocks |
|---|---|---|
| `test:unit` | Domain services (offer normalization, freshness checks, output filtering), authorization decisions (per TA-011), MCP tool handlers with mocked ORM, admin-safe field exposure. | Owns: domain + policy. Mocks: ORM where useful, DB otherwise via fast in-memory test DB. |
| `test:integration` | Real Postgres for catalog + price cache, real Redis price cache, real RabbitMQ for ingestion events, MCP server transport (stdio/HTTP) end-to-end, Django Admin permission tests. | Owns: persistence + MCP transport. |
| `test:contract` | TA-002: `CatalogOffer`, `SearchQuery`, freshness/source metadata. TA-007: **provider side** of MCP tool schemas — Catalog is the source of truth for each tool's input/output schema. | Owns: provider view of TA-002 + TA-007. |
| `test:e2e` | Catalog lookup invoked from Agent API; authorization denial path; provider-unavailable degraded response. | — |
| `test:eval` | RAG retrieval relevance, citation accuracy, freshness — see [chatbot evaluation](./chatbot-evaluation.md#rag-evaluation). | Embeddings: cached/recorded. |
| `coverage` | Lines + branches; report path `travel-catalog/coverage/`. | — |

## Data Ingestion (`data-ingestion/`)

Stack: Python, Celery, RabbitMQ, scheduled jobs.

| Command | What it covers | Owns / mocks |
|---|---|---|
| `test:unit` | Provider response normalizers, idempotency-key derivation, retry/backoff config, DLQ classification, scheduled-job time math. | Owns: normalization + policy. Mocks: provider HTTP, broker. |
| `test:integration` | Real RabbitMQ consumer, real Postgres writes through Travel Catalog domain (in-process or via testcontainers), scheduled-job harness, DLQ flow. | Owns: broker/worker behavior. Mocks: provider HTTP via recorded fixtures. |
| `test:contract` | Provider adapter fixture compatibility (recorded provider responses → normalized rows must match TA-002 catalog row shape); catalog write contract from TA-004. | Owns: provider adapter input + catalog write output. |
| `test:e2e` | Provider-unavailable fallback path observable from chat. Asserts staleness markers propagate. | — |
| `test:eval` | n/a (freshness asserted indirectly via RAG eval). | — |
| `coverage` | Lines + branches; report path `data-ingestion/coverage/`. | — |

## Chat Widget (`chat-widget/`)

Stack: TypeScript, React, SSE, REST.

| Command | What it covers | Owns / mocks |
|---|---|---|
| `test:unit` | Component rendering, composer behavior, SSE parser, reconnect/backoff logic, error-state rendering, a11y smoke (axe). | Mocks: Agent API via MSW or fetch stub. |
| `test:integration` | Against a local mock Agent API serving recorded SSE streams; full widget mount in jsdom or a headless browser; verifies streaming UX, partial-message handling, abort. | Mocks: only the LLM (i.e., the recorded SSE is deterministic). |
| `test:contract` | TA-002: consumer-side schema-snapshot tests against the committed JSON Schemas for `ConversationEvent`, request/response REST shapes. **Snapshot must match the committed Pydantic-derived schema in `docs/contracts/json-schema/`.** | Owns: consumer view. |
| `test:e2e` | Playwright/Cypress against the full stack via `docker compose`, with mocked LLM. Covers happy-path, invalid input, reconnect, RAG-cited answer, handoff. | — |
| `test:eval` | n/a directly; UX assertions stay in e2e. | — |
| `coverage` | Lines + branches; report path `chat-widget/coverage/`. | — |

## Infra (`infra/`)

Out of scope for TA-013 testing strategy beyond lint/validate (`terraform validate`, `tflint`). E2E uses local containers, not deployed AWS.

## Conventions Mirrored In Each Service README

When a service skeleton lands (TA-003 / TA-004 / TA-005 / TA-006), its README must list each command above with the concrete invocation (e.g. `uv run pytest -m unit`, `pnpm test:unit`). If a service has no meaningful coverage at a given layer yet, it must still expose the command — even if it just prints "no tests yet" and exits 0 — so the workspace-level CI matrix stays uniform.
