# Cross-Session Continuity

Status: **Design proposal under TA-016.**

Owner: TA-016 specifies; TA-003 implements.

## Two distinct flows

| Flow | Meaning | Identity check | Resume behavior |
| --- | --- | --- | --- |
| **SSE reconnect within a session** | Same `conversation_id`, network blip or tab reload. | `session_lock` holder id + idempotency key. | Reattach to the same conversation row, replay missed SSE events. |
| **Returning customer (new session)** | Same `customer_ref`, hours/days later, new conversation. | `customer_ref` resolved via auth or self-identification. | New `conversation_id`, new `trip_intent`. Profile carries; trip does not. |

These are different problems with different memory implications. The rest of this doc handles them separately.

## SSE reconnect within a session

### Trigger

The widget loses its SSE stream (network drop, tab background, server restart) and reopens with the same `conversation_id`.

### Resume rule

1. Widget reopens `GET /conversations/{conversation_id}/stream` with the last `Last-Event-Id` it processed.
2. Agent API checks `conv:{conversation_id}:session_lock`:
   - **Lock absent (expired):** acquire it, replay all `conversation_event.v1` events with `sequence > last_event_id` from Postgres, then continue streaming live.
   - **Lock held by a different holder (live writer elsewhere):** the new connection is a duplicate. Return a 409-equivalent with a hint to wait; the widget falls back to polling `last_event_at` until the existing stream releases. A 5-second **takeover grace period** lets the widget force-close the old stream if it knows it's stale.
   - **Lock held by the same holder id:** unusual (process restart with the same id). Re-attach.
3. The replay is **idempotent on the widget side** because every `conversation_event.v1` has an `event_id` and `sequence`.

### What state needs to persist for resume

| State | Where | Why |
| --- | --- | --- |
| All events with `sequence > last_event_id` | Postgres (`turn`, `message_content`, plus a derived `conversation_event` view) | The replay source. |
| `conv:{id}:turns_window` | Redis | If still warm, prompt assembly continues seamlessly. If evicted, rebuild from Postgres. |
| `conv:{id}:intent_draft` | Redis | Same. Rebuild from `extracted_fact_row`. |
| `conv:{id}:summary_cache` | Redis | Same. Rebuild from latest `rolling_summary` row. |
| `conv:{id}:token_budget_state` | Redis | If evicted, recompute by summing `llm_usage_event.cost_usd_estimate` over the conversation. |
| `conv:{id}:inflight_tool_calls` | Redis | A tool call in flight at the moment of disconnect is a problem: the call may complete and write to Postgres while the widget is offline. Resume must replay the `tool_call_completed` event from Postgres. The reaper handles stuck entries. |

### Mid-turn disconnect

If the widget disconnects mid-stream:

- The graph node finishes the turn server-side (don't cancel work that's halfway done).
- All events land in Postgres.
- On reconnect, the widget gets the missing events via replay.
- If the LLM call itself was in flight at disconnect and produced no response (e.g., the LLM provider timed out), the turn ends with an `error` event — same as any failed turn.

### Idempotency guarantee for POSTs

The widget may retry `POST /conversations/{id}/messages` with the same `request_id` after a network blip. The `conv:{id}:idemp:{request_id}` Redis key holds the assigned `turn_id` for 10 minutes. A second POST returns the same `turn_id` and an SSE resume token, never starts a new turn.

## Returning customer (new session)

### What we know about the customer at session start

- **Authenticated case:** Auth gives us `customer_ref` directly.
- **Anonymous start that self-identifies:** Conversation begins with `customer_ref=null`. When the user identifies (email, loyalty number, etc.) and the assistant captures it with `is_user_confirmed=true`, we resolve to `customer_ref` via a Catalog MCP lookup (proposed tool: `catalog.resolve_customer`) and set `conversation.customer_ref` on the existing row.
- **Anonymous throughout:** The conversation stays unattributed. `customer_ref` remains null. The conversation lives in `agent_db` like any other; no profile sync occurs. Retention follows the anonymous policy in TA-011.

### What carries over to the new conversation

| Carries (durable across sessions) | Starts fresh (per conversation) |
| --- | --- |
| `customer_profile.v1` (identity, persistent preferences, loyalty, consent grants) — read via `customer_profile_snapshot` + MCP refresh | `trip_intent.v1` — a new trip is a new intent. We never reuse a prior `trip_intent_id`. |
| Active `consent_grant` rows (Postgres) | All `extracted_fact_row`s with `target_aggregate='trip_intent'` |
| Historical `conversation_summary.v1` rows (read-only, for the human-agent UI and analytics) | All `rolling_summary`s and the verbatim `turns_window` |
| `customer_ref` itself | New `conversation_id`, new SSE stream, new token budget |

**Hard rule:** trip intent never carries. A returning customer who said "I want to go to Phuket in August" three weeks ago does not get that pre-loaded — they might have changed their mind. The prompt may *mention* prior trips (from `conversation_summary` if surfaced), but slot-filling starts from zero.

### Optional "prior context" prompt slot

TA-015 may choose to inject a short "you have spoken to this customer before" hint into the system prompt — e.g., last conversation date and a one-line recap from the latest `conversation_summary.recap_text`. This is a **prompt feature**, not a state-carryover. The new conversation's `trip_intent_id` is independent.

### What the conversation-start path does

1. Resolve `customer_ref` (via auth or anonymous start with later identification).
2. If `customer_ref` is known:
   - Read or refresh `customer_profile_snapshot` per `customer-profile-sync.md`.
   - Hydrate `customer_profile_working` Redis key.
   - Add `customer_ref` to `cust:{ref}:active_conversations` set.
   - Optionally read the latest `conversation_summary` for prompt-side prior-context hint.
3. If anonymous: skip profile sync entirely.
4. Insert a new `agent.conversation` row with status `draft`.
5. Stream the first turn.

### Trip-intent abandonment

A customer leaves mid-conversation without sending a "thanks, that's all" message:

- After 24h of silence the conversation root TTL expires in Redis; the conversation stays in Postgres with status still `draft` or `ready_for_summary`.
- A **closer sweeper** (background job) marks any conversation in `draft` with no events in 24h as `abandoned` and writes a terminal `conversation_summary.v1` with `handoff_reason=null`, listing all `missing_fields`. This makes the conversation queryable by the human-agent UI ("here is a customer who started planning and bailed").
- Retention of the abandoned conversation's `message_content` follows TA-011's normal window. The terminal summary survives longer (it has no raw PII beyond what is in `customer_profile_snapshot`).
- A returning customer with an `abandoned` conversation starts a brand-new conversation. We do not reopen the abandoned one — but the prompt may reference its summary.

### Concurrent conversations by the same customer

The `cust:{customer_ref}:active_conversations` Redis set tracks all live ones. Two parallel conversations by the same customer (e.g., two open browser tabs) are allowed; each has its own `conversation_id`, `intent_draft`, `session_lock`. They share the same `customer_profile_snapshot` and the same `consent_grant` rows. A consent grant in one conversation is visible to the other (Postgres is the source of truth).

## What this implies for the schema

All of the above works against the schema sketched in `durable.md` — no new tables. The only nuance:

- `conversation.customer_ref` is **nullable** and **mutable up to first persistence with a non-null value** (anonymous start → identified). Once non-null, it's set in stone for that conversation row.
- The "abandoned" sweeper is a TA-003 implementation detail; it runs against the existing schema.

## What this is NOT solving

- **Account merge** (anonymous conversation later attributed to a real customer after the fact, e.g., via post-hoc email lookup). Deferred — needs product input.
- **Cross-device same-customer resume** (customer opens chat on phone, then desktop). The data is there in Postgres, but the UX of "do you want to resume your earlier conversation or start a new one?" is a widget concern, not a memory concern.
- **Vector recall of past conversations** as a prompt slot. Deferred to TA-008 (RAG).
