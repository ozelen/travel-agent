# Short-Term Memory (Redis)

Status: **Design proposal under TA-016.**

Owner: TA-016 specifies; TA-003 implements the Redis client interface.

## Conventions

- Connection: `redis://redis:6379/0` (Wave 2 shared convention — Agent API owns `db 0`).
- All keys are namespaced under `conv:{conversation_id}:*`. Cross-conversation keys (e.g., per-customer rate limits) are namespaced under `cust:{customer_id}:*` or `global:*` and called out below.
- Values are JSON-encoded payloads whose shape matches a TA-002 contract by `schema_version`, unless explicitly noted as a derived/counter type.
- TTLs are floors, not ceilings: a key may be deleted earlier by an explicit invalidation. The conversation root TTL is the safety net.
- Encoding is UTF-8. Numbers in counter keys use Redis `INCR`/`INCRBY` semantics.
- Eviction policy: assume `maxmemory-policy=volatile-lru` on the Redis instance — every key here has a TTL, so eviction order tracks usage. Postgres remains the source of truth on cold-miss.

## Conversation root TTL

A single conversation-scoped TTL gate at `conv:{id}:meta` makes the working set garbage-collect together when the conversation goes idle.

| Key | Value | TTL | Notes |
| --- | --- | --- | --- |
| `conv:{id}:meta` | JSON: `{"started_at", "last_event_at", "customer_id", "primary_language", "schema_version": "conversation.v1"}` | 24h sliding (refreshed on every event) | Cites `conversation_event.v1#/$defs/Conversation`. Used as a TTL anchor; other keys inherit this lifetime via explicit `EXPIRE` on write. |

If a conversation goes idle past 24h, the working set evaporates. Postgres still has everything; a returning customer rehydrates from there (`cross-session.md`).

## Key families

### `conv:{conversation_id}:intent_draft`

- **Pattern:** `conv:{conversation_id}:intent_draft`
- **Value shape:** Full `trip_intent.v1` aggregate (one JSON document). Cites `trip_intent.v1`.
- **TTL:** Inherits 24h sliding from `conv:meta`. Hard floor 5 min after last write.
- **Written:** After every extraction node updates a slot. The full aggregate is rewritten (Redis is the hot copy); per-slot history goes to `extracted_fact_row` in Postgres.
- **Invalidated:** On conversation close (`status` transitions to `summarized`, `handed_off`, `abandoned`).
- **Cold-miss rebuild:** Replay latest `extracted_fact_row` per `slot_path` from Postgres for this `conversation_id`.

### `conv:{conversation_id}:turns_window`

- **Pattern:** `conv:{conversation_id}:turns_window` (Redis list, RPUSH / LTRIM to last N).
- **Value shape:** Each element is a compact JSON: `{"turn_id", "sequence", "role", "text", "language", "created_at"}` — a projection over `turn` + `message_content`. The full event stream cites `conversation_event.v1`.
- **TTL:** Inherits 24h sliding.
- **N (window size):** Configurable. Default proposal: **last 8 turns** verbatim. Beyond N, the prompt uses `summary_cache`.
- **Written:** RPUSH on every persisted turn; LTRIM after each push to keep length ≤ N.
- **Invalidated:** On conversation close.
- **Cold-miss rebuild:** `SELECT … FROM turn JOIN message_content … WHERE conversation_id=? ORDER BY sequence DESC LIMIT N`.

### `conv:{conversation_id}:summary_cache`

- **Pattern:** `conv:{conversation_id}:summary_cache`
- **Value shape:** Latest `rolling_summary.v1` aggregate. Cites `summary.v1#/$defs/RollingSummary`.
- **TTL:** Inherits 24h sliding.
- **Written:** Whenever the summarizer produces a new version (see `summarization.md`).
- **Invalidated:** On conversation close (replaced implicitly by `conversation_summary.v1` written only to Postgres).
- **Cold-miss rebuild:** `SELECT * FROM rolling_summary WHERE conversation_id=? ORDER BY version DESC LIMIT 1`.

### `conv:{conversation_id}:inflight_tool_calls`

- **Pattern:** `conv:{conversation_id}:inflight_tool_calls` (Redis hash, field = `tool_call_id`).
- **Value shape per field:** Partial `mcp_tool_call.v1` — `{"tool_call_id", "tool_name", "args", "auth", "status": "in_flight", "started_at"}`. Cites `mcp_tool_call.v1` (with `status` extended in-process to `in_flight`; final write to Postgres uses one of the canonical enum values).
- **TTL:** Per-field implicit (the hash inherits the conversation TTL); hard floor: each in-flight entry must be reaped after **2× the MCP tool timeout**.
- **Written:** Set on `tool_call_started`; deleted on `tool_call_completed` after the row is written to `mcp_call_event` in Postgres.
- **Invalidated:** On completion, on conversation close, or by a reaper for stuck entries (`status` then logged as `timed_out`).
- **Purpose:** Lets the SSE stream emit `tool_call_started` and a subsequent `tool_call_completed` to the widget without re-reading Postgres.

### `conv:{conversation_id}:token_budget_state`

- **Pattern:** `conv:{conversation_id}:token_budget_state` (Redis hash).
- **Value shape:** `{"state": "NORMAL|WARNED|FALLBACK|CUTOFF", "cost_usd_estimate", "tokens_input_total", "tokens_output_total", "model_swapped_to", "last_transition_at"}`. The state machine and thresholds come from `docs/observability/cost-controls.md`. The per-call ledger cites `observability.v1#/$defs/TokenUsage`.
- **TTL:** Inherits 24h sliding.
- **Written:** After each LLM call, the hash is updated: `HINCRBYFLOAT cost_usd_estimate <delta>`, then a Lua script (or pipelined check-and-set) evaluates whether the next threshold has been crossed and writes the new `state`.
- **Stickiness:** State only moves "downward" (NORMAL → WARNED → FALLBACK → CUTOFF). Never upgrades within a conversation.
- **Invalidated:** On conversation close. Postgres `llm_usage_event` is the recompute source.
- **Per-turn counter (sub-key):** `conv:{id}:token_budget_state:turn:{turn_id}` — a short-lived counter to enforce per-turn caps. TTL = 10 min.

### `conv:{conversation_id}:customer_profile_working`

- **Pattern:** `conv:{conversation_id}:customer_profile_working`
- **Value shape:** `customer_profile.v1` projection (subset Agent API needs for prompt assembly: identity, language, persistent preferences, consent scopes granted). Cites `customer_profile.v1`.
- **TTL:** Inherits 24h sliding.
- **Written:** On conversation start (hydrated from `customer_profile_snapshot` in Postgres, refreshed via MCP per `customer-profile-sync.md`).
- **Invalidated:** On conversation close, or on an explicit profile change inside the conversation (e.g., the user grants a new consent scope — written to Postgres `consent_grant` and then refreshed here).
- **Note:** Read-only for prompt assembly. Writeback to Catalog goes through the path in `customer-profile-sync.md`, not through this key.

### `conv:{conversation_id}:idemp:{request_id}`

- **Pattern:** `conv:{conversation_id}:idemp:{request_id}`
- **Value shape:** `{"turn_id", "first_seen_at", "sse_resume_token"}`. Not a TA-002 contract — internal replay-safety token.
- **TTL:** 10 minutes (covers SSE reconnect window + network blips).
- **Written:** On first arrival of a `POST /conversations/{id}/messages` with a client-generated `request_id`.
- **Invalidated:** Lazy — TTL only. A subsequent identical request returns the cached `sse_resume_token` instead of starting a new turn.

### `conv:{conversation_id}:session_lock`

- **Pattern:** `conv:{conversation_id}:session_lock`
- **Value:** Opaque holder id (e.g., `{pod_id}:{process_id}:{stream_id}`).
- **TTL:** 60 seconds, **renewed every 15 seconds** while the SSE stream is alive (heartbeat).
- **Written:** `SET … NX EX 60` on stream open.
- **Invalidated:** On graceful stream close (`DEL`), on expiry (client dropped), or on takeover by a same-customer reconnect (see `cross-session.md` for the takeover rule — last writer wins after a 5s grace period).
- **Purpose:** Ensures one writer per conversation. Concurrent SSE streams on the same `conversation_id` either reattach to the existing stream (within the grace period) or wait for the lock to expire.

### `conv:{conversation_id}:summary_lock`

- **Pattern:** `conv:{conversation_id}:summary_lock`
- **Value:** Holder id.
- **TTL:** 30 seconds.
- **Written:** Before running the summarizer node so two graph instances don't double-summarize.
- **Invalidated:** On completion or expiry.

### Cross-conversation keys (not under `conv:`)

| Key | Value | TTL | Purpose |
| --- | --- | --- | --- |
| `cust:{customer_id}:active_conversations` | Redis set of `conversation_id` | 24h sliding | Quick check of whether a returning customer has an open session. Used by `cross-session.md` resume logic. |
| `cust:{customer_id}:profile_snapshot_freshness` | ISO-8601 timestamp string | TTL = profile refresh interval (see `customer-profile-sync.md`) | If absent, force an MCP refresh on next conversation start. |
| `cust:{customer_id}:rate_limit:msgs_per_minute` | Counter | 60s | Anti-abuse. Cites no TA-002 contract — internal counter only. |
| `global:cost_budget:daily:{env}` | Counter (`cost_usd_estimate` total) | End-of-UTC-day | TA-010 global cap. Read-only in Agent API; written by every LLM call. |

## Eviction summary

| Trigger | Effect |
| --- | --- |
| Conversation closes (`summarized` / `handed_off` / `abandoned`) | All `conv:{id}:*` keys explicitly `DEL`. Postgres rows remain. |
| Conversation idle 24h | TTL expires every `conv:{id}:*` key naturally; next message rehydrates from Postgres. |
| Redis instance under memory pressure | `volatile-lru` evicts coldest keys first. All keys here have TTLs, so eviction is safe — cold-miss falls back to Postgres. |
| Pod restart | Redis survives. State continues. |
| Redis flush / failure | Agent API rehydrates per "Cold-miss rebuild" for each key family. Conversations in mid-turn lose their SSE lock and may need a one-message replay. |

## What is intentionally NOT in Redis

- **Raw user text beyond the recent-turns window.** Lives only in `message_content` (Postgres), gated by retention policy (TA-011).
- **Consent grants.** Always Postgres. Reading from Redis would risk a "yes, the user said yes" false positive after cache desync.
- **Final `conversation_summary.v1`.** Written once at close, read rarely — no Redis copy.
- **Vector embeddings / long-term semantic memory.** Deferred to TA-008.
- **Catalog data** (offers, freshness, prices). Catalog owns its own caching; Agent API stores only the `mcp_tool_call.v1` summaries.
