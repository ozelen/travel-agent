# Customer Profile Sync

Status: **Design proposal under TA-016.**

Owner: TA-016 specifies the contract; TA-003 implements; TA-007 owns the MCP tools on the Catalog side.

## Boundary rule

Per **ADR-0001**, Travel Catalog is authoritative for customer identity and profile. Agent API:

- **Never** reads or writes `catalog_db` directly.
- Holds a **read-mostly snapshot** in `agent.customer_profile_snapshot` (see `durable.md`).
- Pulls fresh data via an MCP **read** tool exposed by Catalog.
- Pushes changes back via either an MCP **write** tool (sync) or a RabbitMQ **event** (async). The choice is fixed below.

The whole point of this boundary is to keep Catalog as the single policy enforcement point for travel-data-related authorization. Agent API treats `customer_ref` as opaque.

## Contracts in play

- `customer_profile.v1` (see `docs/contracts/json-schema/customer_profile.json`) — the aggregate shape.
- `mcp_tool_call.v1` — every MCP read or write is audited via this envelope.
- `customer_profile.v1#/$defs/ConsentRecord` — consent scopes that gate which fields we may store at all.

## Inbound: refreshing the snapshot from Catalog

### MCP read tool

- Tool name (proposed): `catalog.read_customer_profile`. Final name owned by TA-007.
- Args: `{customer_ref}`.
- Result: a full `customer_profile.v1` aggregate, or a 404-equivalent error if the ref is unknown.
- Auth: `principal_kind=service`, `principal_id={agent_api_service_id}`, scopes include `profile:read`. Cites `mcp_tool_call.v1#/$defs/AuthPrincipal`.

### When the refresh runs

| Trigger | Behavior |
| --- | --- |
| **Conversation start with a known `customer_ref`** | Always refresh if `cust:{customer_ref}:profile_snapshot_freshness` is absent OR older than `profile_max_age` (proposal: **15 minutes**). |
| **Anonymous start, then customer identifies mid-conversation** | Refresh immediately on identification. |
| **`customer_profile_snapshot.is_stale = true`** (set by an inbound async event from Catalog, see below) | Refresh on next read. |
| **Periodic sweeper** | A background job re-pulls snapshots older than `profile_max_age_hard` (proposal: **24 hours**) for all customers in `cust:*:active_conversations`. |

### Partial-snapshot tolerance

If Catalog returns a `customer_profile.v1` missing some optional fields (e.g., no `loyalty_memberships`, `email` not yet captured), we accept the partial. The Pydantic adapter on Agent API side uses the same `customer_profile.v1` schema as Catalog; missing optional fields stay null. We do **not** synthesize values from a previous snapshot — we trust the latest pull as the new truth.

### Failure behavior on refresh

- If the MCP tool fails (`timed_out`, `failed`, `denied`) and a prior snapshot exists, keep using the existing snapshot but mark `is_stale=true` so the next opportunity retries.
- If no prior snapshot exists and the MCP tool fails, the conversation proceeds with `customer_profile_working` empty. Prompt assembly (TA-015) must tolerate missing profile fields gracefully.
- All failures land in `mcp_call_event` with the canonical `ToolCallStatus`.

## Outbound: writeback to Catalog

**Decision: outbound preference updates flow via an MCP write tool, not via RabbitMQ events.** Rationale below.

### MCP write tool

- Tool name (proposed): `catalog.update_customer_preferences`. Owned by TA-007.
- Args: `{customer_ref, updates: ExtractedFact[]-per-slot, source: 'agent', source_conversation_id, source_turn_id, consent_assertions: [...]}`.
- Result: `{updated_at, accepted_slots[], rejected_slots[]}` so Agent API can record what stuck.
- Auth: service principal with `profile:write` scope.

### Why MCP (sync) over RabbitMQ (async)

| Concern | MCP write tool (sync) | RabbitMQ event (async) | Winner |
| --- | --- | --- | --- |
| **Auth + policy enforcement** | Catalog enforces inline on the call; rejections surface as `denied` immediately. | Catalog consumer enforces; rejections are out-of-band. | MCP |
| **Consent gating** | Caller asserts consent scopes; Catalog cross-checks against its own consent store before accepting. | Same, but with a delay. | MCP |
| **Idempotency** | `tool_call_id` is the idempotency key end-to-end. | Needs a separate idempotency token on the message. | MCP |
| **Per-conversation auditability** | Lands in `mcp_call_event` next to all other tool calls. | Lands in a different table / log. Joining is harder. | MCP |
| **Throughput** | Bounded by tool latency. Fine for our volumes. | Async absorbs spikes. | RabbitMQ — but we don't have spikes here. |
| **Conflict resolution** | Catalog can return "version conflict, here is the latest" inline. | Async path can't. | MCP |
| **Failure visibility** | Surfaces in the live UI flow if needed. | Silent until a follow-up. | MCP |

Net: MCP. The only scenario where async would win is bulk backfill, which we do not need.

### When the writeback fires

The writeback is **NOT** every turn — that would churn the profile on every word. Instead:

| Trigger | What gets written |
| --- | --- |
| **At terminal summary (close)** | All `customer_profile.v1` slot updates accumulated during the conversation where `is_user_confirmed=true`, gated by active consent grants. This is the primary writeback. |
| **On explicit user confirmation of a profile change mid-conversation** | Only the changed slot. Example: user says "actually, my preferred currency is EUR now" and the assistant confirms — that single slot writes back immediately so a parallel reader sees the change. |
| **NOT on every extraction.** | Low-confidence or unconfirmed inferences stay in `extracted_fact_row` only. They never leave Agent API. |

The "every turn" anti-pattern is rejected: it creates noisy churn in Catalog and is the wrong semantic — extractions are guesses until confirmed.

### Idempotency

- The MCP call's `tool_call_id` doubles as the idempotency token. If Agent API retries the same writeback (e.g., terminal summary fired twice across a crash recovery), Catalog must return success without double-applying.
- Catalog records the `audit_id` so the customer-portal team can trace "who changed this field".

### Consent gating

Writeback is **blocked** for any slot whose target consent scope is not granted:

| Slot family | Required consent scope |
| --- | --- |
| `customer_profile.preferences.*` | `store_profile` |
| `customer_profile.email`, `phone_e164`, `display_name`, `given_name`, `family_name` | `store_profile` |
| `customer_profile.date_of_birth` | `store_profile` (and a separate "sensitive PII" sub-scope — TA-011 decides whether to split). |
| `customer_profile.loyalty_memberships` | `store_profile` |
| `customer_profile.consents` (new grants) | The grant itself is the consent — no precondition. Always allowed. |
| `customer_profile.accessibility_needs`, `dietary_needs`, `medical_needs` | `store_profile` (these are sensitive — TA-011 may require an explicit sub-scope). |

Agent API includes `consent_assertions` in the MCP write args. Catalog re-checks against its own consent store and rejects on mismatch. Either side detecting the mismatch logs a `denied` `mcp_call_event`.

If a slot is blocked, the in-conversation `extracted_fact_row` still exists (audit), but it never leaves Agent API. At customer deletion (TA-011), it is cascade-deleted with the conversation.

### Conflict resolution

Catalog can return `version conflict` if its profile has moved since the snapshot we held:

1. Agent API immediately re-pulls the latest profile via `catalog.read_customer_profile`.
2. The summarizer / a small reconciliation routine decides what to do:
   - If the conflict is on a slot the user just confirmed → re-submit with the new base version (write wins, because explicit user confirmation > silent Catalog-side change).
   - If the conflict is on a slot the user has not touched → drop our write for that slot, keep Catalog's value.
3. Conflict outcomes are logged in `mcp_call_event.metadata`.

## Inbound async path (Catalog → Agent API)

Catalog may emit `customer_profile.updated` events on RabbitMQ when an admin or the customer-portal changes a profile outside any active conversation. Agent API:

- Subscribes to a topic exchange (proposed: `customer.profile.updated.v1`).
- On receipt with `customer_ref` in `cust:*:active_conversations`: marks the matching `customer_profile_snapshot.is_stale=true`. The next prompt read triggers a refresh.
- On receipt with `customer_ref` not in active conversations: lazy — invalidate `cust:{ref}:profile_snapshot_freshness` so the next conversation start refreshes.

This async path is **invalidation only** — not an update. The actual fresh data is fetched via the MCP read tool. This keeps the canonical-source rule clean.

## Refresh policy summary (TTLs and intervals)

| Knob | Proposal | Configurable |
| --- | --- | --- |
| `profile_max_age` (soft) — refresh on conversation start if older | 15 min | Yes |
| `profile_max_age_hard` (sweeper) — force refresh for active customers | 24 h | Yes |
| `cust:{ref}:profile_snapshot_freshness` Redis TTL | = `profile_max_age` | Tied to above |

## Where the boundary holds in code paths

- LangGraph state has a `customer_profile` field of type `customer_profile.v1`. Reads come from `customer_profile_working` in Redis. Writes never happen here — graph nodes that "update the profile" emit a `customer_profile.update` intent that the close-time writeback collects.
- The Postgres `customer_profile_snapshot` row is **the only** place customer-profile JSON lives in Agent API durable storage. Conversation-scoped tables never embed a full profile.
- Prompt assembly (TA-015) reads `customer_profile_working` only — never queries Catalog directly.
