# Agent API Memory Architecture

Status: **Design proposal under TA-016.** Specifies the memory layers Agent API will use. No Python yet — TA-003 implements against this spec.

Owner: TA-016. Cross-cuts TA-002 (contracts), TA-003 (skeleton), TA-010 (token controls), TA-011 (security), TA-013 (goldens), TA-015 (prompts), TA-008 (RAG, deferred).

## Why two layers

Agent API has two distinct memory needs that pull in opposite directions:

- **Working set for the live turn** — sub-second reads on every LLM call, replay-safe over SSE reconnects, throw-away after the conversation ends. Lives in **Redis** (`redis://redis:6379/0`).
- **Auditable record of what happened and what we learned** — survives restarts, queryable for support, joinable for observability, gated by consent and retention. Lives in **Postgres** (`agent_db`).

A third layer — long-term semantic memory across conversations — is **deferred to TA-008 (RAG)**. This spec does not propose vector memory.

## Layer responsibilities at a glance

| Layer | Stores | Lifetime | Authority |
| --- | --- | --- | --- |
| Redis (`db 0`) | Per-conversation working set: current `trip_intent.v1` draft, recent turns window, latest `rolling_summary.v1`, in-flight `mcp_tool_call.v1` records, token-budget counters (TA-010), idempotency keys, SSE session lock. | TTL-bound; conversation-scoped. | **Cache**. Authoritative copy lives in Postgres. |
| Postgres `agent_db` | `conversation`, `turn`, `message_content`, `extracted_fact_row`, `rolling_summary`, `conversation_summary`, `llm_usage_event`, `mcp_call_event`, `customer_profile_snapshot`, `consent_grant`. | Per retention policy (TA-011). | **Source of truth** for Agent API state. |
| Catalog (via MCP) | Customer profile (durable identity + persistent preferences), travel data. | Catalog-defined. | **Source of truth** for customer profile and travel data (ADR-0001). |

Agent API **never** reads or writes `catalog_db` directly. Customer-profile data flows in via an MCP read tool and flows out via an MCP write tool or an async event — see `customer-profile-sync.md`.

## Decision matrix: Redis vs Postgres

| Family / data | Layer | Why |
| --- | --- | --- |
| Current `trip_intent.v1` draft for the live conversation | Redis (hot copy) + Postgres (snapshot per turn via `extracted_fact_row`) | Read on every turn, mutated by every extraction. Redis avoids a round-trip per token-budget check. Postgres rows are the audit trail. |
| Last N verbatim turns (the prompt's recent-turns window) | Redis | Prompt assembly reads it every turn; Postgres has all turns but joining N rows per token is wasteful. |
| `rolling_summary.v1` (current version) | Redis (latest) + Postgres (every version) | Prompt reads the latest each turn; we keep every version for replay and debugging. |
| `conversation_summary.v1` (terminal) | Postgres only | Written once at close, read rarely. |
| `mcp_tool_call.v1` in flight | Redis (until completion) | Streaming UI needs to render `tool_call_started` before `tool_call_completed`. After completion the row is written to Postgres and the Redis key is dropped. |
| `mcp_tool_call.v1` completed | Postgres (`mcp_call_event`) | Audit + cost ledger. |
| `llm_usage_event` (token + cost ledger) | Postgres | Finance and per-conversation enforcement source of truth (TA-010). Counters in Redis are derived. |
| Token-budget state machine counters (NORMAL / WARNED / FALLBACK / CUTOFF — TA-010) | Redis | Hot path; every LLM call checks. Sticky for the conversation, then dropped. |
| Idempotency keys for `POST /conversations/{id}/messages` and SSE replay | Redis | Short-lived; only needs to survive a few seconds to minutes. |
| SSE session lock (one writer per `conversation_id`) | Redis | Distributed lock with TTL. |
| `customer_profile.v1` snapshot | Postgres (`customer_profile_snapshot`) + Redis (per-conversation working copy) | Catalog is authoritative; we cache a snapshot per conversation to avoid an MCP round-trip on every turn. |
| Consent grants | Postgres (`consent_grant`) — never Redis | Legal record; must survive everything. |
| Raw user text | Postgres (`message_content.raw_text`) with retention policy from TA-011 | Audit + replay; PII-heavy. Never in Redis longer than the turn. |

## Lifecycle of a turn through memory

### Write path (user sends a message)

1. **Idempotency check (Redis).** The widget includes a client-generated request id. Agent API checks `conv:{id}:idemp:{req_id}` — if present, returns the cached SSE replay token; otherwise sets the key with a short TTL.
2. **Acquire SSE session lock (Redis).** `conv:{id}:session_lock` ensures one active writer per conversation. Reconnects within the lock TTL re-attach to the same stream; expired locks allow a fresh attach.
3. **Persist the raw turn (Postgres).** Insert into `turn` and `message_content`. The raw text is the legal record.
4. **Update working set (Redis).** Append the user message to `conv:{id}:turns_window` (trim to last N), refresh `conv:{id}:last_event_at`.
5. **Hydrate the LangGraph state.** Read `intent_draft`, `turns_window`, `summary_cache`, `customer_profile_working`, `token_budget_state` from Redis; fall back to Postgres if Redis is cold (after redeploy).
6. **Run graph nodes** — extraction, validation, optional MCP tool call, LLM response generation. See `summarization.md` for when summarization runs inside this loop.
7. **Persist deltas (Postgres + Redis).**
   - Every new extracted slot → one `extracted_fact_row` in Postgres + update `intent_draft` in Redis.
   - Every MCP call → in-flight `inflight_tool_calls` Redis hash during the call, then a final `mcp_call_event` row in Postgres on completion.
   - Every LLM call → one `llm_usage_event` row in Postgres; the Redis token-budget counters increment.
   - If summarization fired → new `rolling_summary` row in Postgres + update `summary_cache` in Redis.
8. **Release the SSE session lock** when the turn completes (or let it expire if the client disconnects).

### Read path (prompt assembly for the next LLM call — TA-015 owns prompt shape)

The prompt reads, **in order**, from Redis with Postgres fallback:

1. **`customer_profile_working`** — name, language, persistent preferences, consent scopes — for personalization slots.
2. **`summary_cache`** (latest `rolling_summary.v1`) — for context beyond the recent-turns window.
3. **`turns_window`** (last N verbatim turns) — for tight short-term context.
4. **`intent_draft`** (current `trip_intent.v1`) — for slot-filling and "what do I still need to ask".
5. **`token_budget_state`** — to know whether we are in NORMAL / WARNED / FALLBACK / CUTOFF and adjust model choice + context size (TA-010).

If Redis is cold (e.g., after redeploy), Agent API rehydrates from Postgres:

- `intent_draft` ← latest values per slot from `extracted_fact_row` for this `conversation_id`.
- `turns_window` ← last N rows of `turn` + `message_content`.
- `summary_cache` ← latest `rolling_summary` row by `version desc`.
- `customer_profile_working` ← `customer_profile_snapshot` row, refreshed via MCP if stale (see `customer-profile-sync.md`).
- `token_budget_state` ← recomputed by summing `llm_usage_event.cost_usd_estimate` for this `conversation_id`.

## Document index

- `README.md` — this overview.
- `short-term.md` — Redis key schema, TTLs, eviction.
- `durable.md` — Postgres `agent_db` schema outline (DDL sketch, contract cross-references).
- `summarization.md` — rolling-summary policy + walkthrough against the 6 TA-013 goldens.
- `customer-profile-sync.md` — read + writeback path to Catalog over MCP / events.
- `cross-session.md` — returning-customer flow, SSE reconnect, what carries vs starts fresh.
- `privacy-retention.md` — PII inventory, consent gating, retention windows, deletion cascade hooks.
- `open-questions.md` — decisions deferred to TA-011 / TA-008 / product.

## Cross-references

- Contracts: `docs/contracts/json-schema/*` (`extracted_fact.v1`, `trip_intent.v1`, `customer_profile.v1`, `conversation_event.v1`, `mcp_tool_call.v1`, `summary.v1`, `observability.v1`, `catalog.v1`).
- ADR: ADR-0001 — Agent API must not access Catalog DB directly.
- Observability: `docs/observability/cost-controls.md` — the state machine whose counters live in Redis.
- Goldens: `docs/testing/fixtures/golden/01..06-*.yaml` — summarization policy is validated against these.
