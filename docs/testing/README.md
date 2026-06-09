# Test Strategy

> Status: Strategy draft. No test code exists yet. This document defines the rules of the road for everyone implementing services under TA-003 / TA-004 / TA-005 / TA-006.

Owner of this folder: TA-013 Test Strategy And Coverage.

This document and the rest of `docs/testing/` define **what** is tested at each layer, **how** layers stay separated, and **which** signals must be green before merge. Concrete tooling choices (test runners, assertion libraries) belong in each service README, not here — this strategy intentionally constrains shape, not framework.

## Principles

1. **Altitude over implementation.** Each layer answers a different question. Don't fix a contract problem with an e2e test, and don't validate UX with a unit test.
2. **No live external dependencies in CI.** No live LLM, no live travel data provider, no live RAG corpus. All external surfaces are mocked, recorded, or stubbed by default. A separate opt-in `test:live` job exists per service for manual smoke runs.
3. **Contracts before internals.** TA-002 schemas are the integration currency. Every service tests its side of the contract before testing its own internals.
4. **Determinism is a feature.** Flaky tests are bugs. See [Flake policy](./ci-gates.md#flake-policy).
5. **Coverage is a guard, not a goal.** Coverage thresholds catch regressions in test discipline. They do not certify correctness. See [CI gates](./ci-gates.md).
6. **PII never enters fixtures.** All golden conversations, personas, and snapshots use synthetic data. See [test data](./test-data.md).
7. **Evaluation is testing.** Chatbot quality is measured by the [evaluation pack](./chatbot-evaluation.md), not vibes.

## Test Pyramid For This Project

```
                        ┌──────────────────────┐
                        │  Evaluation (eval)   │   chatbot quality, RAG quality
                        │   golden + scored    │   nightly; non-blocking initially
                        ├──────────────────────┤
                        │     E2E (e2e)        │   user-visible flows across services
                        │  full stack, mocked  │   blocking smoke subset; full nightly
                        │   externals          │
                        ├──────────────────────┤
                        │  Contract (contract) │   shared schemas (TA-002),
                        │  consumer + provider │   MCP tool surface (TA-007)
                        ├──────────────────────┤
                        │ Integration (integration) │ real Postgres/Redis/RabbitMQ
                        │  one-service slice   │   provider adapters with recorded
                        │                      │   fixtures
                        ├──────────────────────┤
                        │     Unit (unit)      │   pure logic, fast, isolated
                        │  in-process, mocked  │   the broad base
                        │   collaborators      │
                        └──────────────────────┘
```

Heights (top = fewer, slower, more expensive; bottom = many, fast, cheap).

### What Each Layer Means Here

| Layer | Question it answers | Bound | Externals |
|---|---|---|---|
| **unit** | Does this function/class/component do its job? | In-process, single module. | Mocked. |
| **integration** | Does this service work with its own real infra (Postgres, Redis, RabbitMQ, embeddings index)? | Single service, real local infra. | Mocked at the service boundary (no peer service over the wire). |
| **contract** | Does this service honor its side of a TA-002 / TA-007 schema? | Schema vs. payload. | None — schemas are the bound. |
| **e2e** | Does the user-visible flow work across services? | Multi-service via `docker compose` or equivalent. | LLM, travel provider, RAG corpus mocked deterministically. |
| **evaluation** | Is the chatbot good enough to ship? | Full Agent API + Catalog stub. | LLM real or recorded; provider mocked; RAG fixed corpus. |

### Examples Per Service

| Service | unit | integration | contract | e2e (its part) | evaluation |
|---|---|---|---|---|---|
| **agent-api** | Pydantic validators on `TripIntent`, token accounting math, LangGraph node logic with mocked LLM client, SSE event serializers. | Redis-backed session store, Postgres-persisted conversation, MCP client against a fake MCP server, SSE stream round-trip. | TA-002 `ConversationEvent`, `TripIntent`, `Summary` schema compatibility; TA-007 MCP tool I/O schemas from the consumer side. | Drives full chat flow with mocked LLM. | Golden conversations, extraction accuracy, refusals, token budget — see [chatbot evaluation](./chatbot-evaluation.md). |
| **travel-catalog** | Domain service logic (offer filtering, freshness checks), authorization decisions, MCP tool handlers with mocked DB. | Real Postgres, real RabbitMQ for catalog refresh events, real Redis price cache, MCP server transport. | TA-002 `CatalogOffer`, `SearchQuery`; TA-007 MCP tool schemas from the provider side (the source of truth). | Catalog lookup from Agent API e2e. | RAG retrieval relevance, citation accuracy — see [chatbot evaluation](./chatbot-evaluation.md#rag-evaluation). |
| **data-ingestion** | Provider response normalizers, idempotency-key derivation, retry/backoff policy, dead-letter classification. | Real RabbitMQ consumer, real Postgres writes through catalog domain, scheduled-job harness. | Provider adapter fixture compatibility (recorded provider responses → normalized rows); catalog write contract from TA-004. | Provider-unavailable fallback path observable in e2e. | N/A directly; freshness metadata is asserted in RAG eval. |
| **chat-widget** | Component rendering, composer behavior, SSE parser, reconnect logic, a11y smoke (axe). | Against a local mock Agent API serving recorded SSE streams. | TA-002 event payloads from the consumer side — schema-snapshot tests. | Playwright against full stack with mocked LLM. | Conversation UX smoke covered by e2e; no per-widget eval. |

## Required E2E Scenarios

Per the agent skill (S-010) and TA-013 acceptance criteria, e2e coverage must include at minimum:

1. Happy-path trip planning (extraction → catalog lookup → summary).
2. Invalid input recovery (date in past, malformed budget).
3. Catalog lookup (MCP `search_hotels` / `search_flights`).
4. RAG answer (policy / destination question with citation).
5. Provider-unavailable fallback (Catalog degraded → graceful answer + no hallucinated availability).
6. Urgent or frustrated customer handoff (`handoff_to_human_agent` MCP tool fires).

These scenarios are owned by TA-012 (Demo Conversation And Evaluation Pack); the test layer that enforces them is e2e + evaluation. See [chatbot evaluation](./chatbot-evaluation.md).

## Where Things Live

| Concern | Document |
|---|---|
| Per-service commands and what each layer covers | [per-service.md](./per-service.md) |
| Contract testing approach (schema snapshot, MCP tools, etc.) | [contracts.md](./contracts.md) |
| Chatbot eval design, scoring, golden dataset | [chatbot-evaluation.md](./chatbot-evaluation.md) |
| CI gates, coverage thresholds, flake policy | [ci-gates.md](./ci-gates.md) |
| Fixtures, factories, synthetic provider data, PII rules | [test-data.md](./test-data.md) |
| Evaluation fixtures (goldens, personas, expected snapshots) | [fixtures/README.md](./fixtures/README.md) |
| Decisions deferred to follow-up | [open-questions.md](./open-questions.md) |

### Fixtures

Concrete evaluation fixtures backing the six required E2E scenarios live under [`fixtures/`](./fixtures/README.md): one YAML golden per scenario, three PII-free `customer_profile.v1` personas, and per-scenario expected JSON snapshots (`trip_intent.final.json`, `conversation_summary.json`, `observability_turn_aggregates.json`, `mcp_tool_calls.json`) that conform to the TA-002 contracts in `docs/contracts/json-schema/`. They feed `test:eval` (replay + score) and `test:contract` (schema parity), and will move to `agent-api/tests/eval/` once TA-003 lands the eval harness — see `fixtures/README.md` for conventions, replay rules, the PII guard checklist, and the regeneration recipe to follow when a contract changes.

## Cross-References

- **TA-001** — service skeletons own actual test command implementation; the names here (`test:unit`, `test:integration`, `test:contract`, `test:e2e`, `coverage`) match the placeholders in repo root README.
- **TA-002** — shared schemas; the substrate for contract tests.
- **TA-007** — MCP tool surface; the substrate for MCP contract + integration tests.
- **TA-008** — RAG; the substrate for retrieval-quality evaluation.
- **TA-010** — observability; tests assert structured logs and token-usage metadata where contracts demand it.
- **TA-011** — security/authorization; contract and integration tests assert authorization decisions on the MCP tool surface.
- **TA-012** — golden conversations and demo scenarios; the source of evaluation pack content.
