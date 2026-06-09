# `agent_db` Schema — Agent API (TA-003)

Status: Baseline, owned by TA-003. Mirrors
`src/agent_api/persistence/models.py` and the Alembic migration at
`migrations/versions/0001_initial.py`. Tables map one-to-one to TA-002
contract families.

## Logical DB

- Instance: shared Postgres (Wave 2 convention) on port `5432`.
- Logical DB name: `agent_db`. Travel Catalog uses `catalog_db` on the
  same instance.
- Connection URL: `AGENT_API_DATABASE_URL=postgresql+psycopg://app:app@postgres:5432/agent_db`.

## Tables

### `conversation`

Header / aggregate row per conversation. Mirrors `conversation.v1`.

| Column | Type | Notes |
|---|---|---|
| `conversation_id` (PK) | `varchar(64)` | matches contract `conversation_id` |
| `customer_id` | `varchar(64)` | indexed |
| `trip_intent_id` | `varchar(64)` | nullable; current trip intent |
| `channel` | `varchar(32)` | default `web_widget` |
| `primary_language` | `varchar(16)` | BCP-47, default `en` |
| `started_at` | `timestamptz` | not null |
| `last_event_at` | `timestamptz` | updated on every event |
| `ended_at` | `timestamptz` | null until terminal |
| `turn_count` | `int` | denormalized |
| `total_tokens` | `bigint` | denormalized |

Indices: `ix_conversation_customer_id (customer_id)`.

### `turn`

One logical user turn. Groups one or more `ConversationEvent` rows.

| Column | Type | Notes |
|---|---|---|
| `turn_id` (PK) | `varchar(64)` | matches contract `turn_id` |
| `conversation_id` (FK → `conversation`) | `varchar(64)` | not null |
| `sequence_start` | `int` | first event sequence in this turn |
| `sequence_end` | `int` | nullable until `turn_completed` |
| `started_at` | `timestamptz` | not null |
| `completed_at` | `timestamptz` | nullable |
| `outcome` | `varchar(32)` | `continued` / `handoff` / `error` |

Indices: `ix_turn_conversation_started (conversation_id, started_at)`.

### `message_content`

Per-event persistence target for `conversation_event.v1`. Raw text is
stored here (consent-gated; redaction rules per TA-010 apply to logs,
not to this store).

| Column | Type | Notes |
|---|---|---|
| `event_id` (PK) | `varchar(64)` | matches contract `event_id` |
| `conversation_id` (FK → `conversation`) | `varchar(64)` | not null |
| `turn_id` (FK → `turn`) | `varchar(64)` | not null |
| `sequence` | `int` | monotonic per conversation |
| `role` | `varchar(16)` | enum string, contract `Role` |
| `type` | `varchar(32)` | enum string, contract `EventType` |
| `text` | `text` | nullable (non-message events have no text) |
| `language_detected` | `varchar(16)` | BCP-47 |
| `language_normalized_to` | `varchar(16)` | default `en` |
| `created_at` | `timestamptz` | not null |
| `metadata` | `jsonb` | free-form per-event extras |

Indices:
- `ix_message_content_conversation_sequence (conversation_id, sequence) UNIQUE` — enforces ordering invariant.
- `ix_message_content_created_at (created_at)` — time-range queries.

### `extracted_fact_row`

One row per extracted fact path. The full `ExtractedFact` envelope is
stored as JSON on `value` to preserve the contract.

| Column | Type | Notes |
|---|---|---|
| `id` (PK) | `bigint` | autoincrement |
| `conversation_id` (FK → `conversation`) | `varchar(64)` | |
| `turn_id` (FK → `turn`) | `varchar(64)` | |
| `trip_intent_id` | `varchar(64)` | nullable; null for customer-profile facts |
| `customer_id` | `varchar(64)` | nullable; null for trip-only facts |
| `path` | `varchar(128)` | e.g. `trip_intent.budget` |
| `value` | `jsonb` | full `ExtractedFact.value` payload |
| `confidence` | `numeric(4,3)` | `[0, 1]` |
| `source` | `varchar(32)` | `utterance` \| `inferred` \| `catalog` \| `provider` \| `agent` \| `system_default` |
| `is_user_confirmed` | `bool` | default false |
| `superseded_by_id` | `bigint` | self-FK; nullable |
| `created_at` | `timestamptz` | not null |

Indices:
- `ix_extracted_fact_conversation_path (conversation_id, path)` — fast read for current draft.
- `ix_extracted_fact_created_at (created_at)` — time-range queries.

### `rolling_summary`

`rolling_summary.v1` rows. One per version per conversation.

| Column | Type | Notes |
|---|---|---|
| `rolling_summary_id` (PK) | `varchar(64)` | |
| `conversation_id` (FK → `conversation`) | `varchar(64)` | not null |
| `version` | `int` | starts at 1 |
| `from_turn_id` | `varchar(64)` | inclusive |
| `to_turn_id` | `varchar(64)` | inclusive |
| `from_sequence` | `int` | |
| `to_sequence` | `int` | |
| `text` | `text` | normalized-language recap |
| `text_language` | `varchar(16)` | default `en` |
| `text_original_language` | `varchar(16)` | when source language differs |
| `open_questions` | `jsonb` | array of strings |
| `known_constraints` | `jsonb` | array of strings |
| `created_at` | `timestamptz` | not null |
| `created_by_model` | `varchar(64)` | |
| `token_count` | `int` | optional |

Indices: `ix_rolling_summary_conversation_version (conversation_id, version) UNIQUE`.

### `conversation_summary`

Terminal `conversation_summary.v1` row. One per conversation.

| Column | Type | Notes |
|---|---|---|
| `conversation_id` (PK, FK → `conversation`) | `varchar(64)` | one row per conversation |
| `trip_intent_id` | `varchar(64)` | nullable |
| `customer_id` | `varchar(64)` | nullable |
| `recap_text` | `text` | not null |
| `recap_language` | `varchar(16)` | default `en` |
| `urgency` | `varchar(16)` | contract enum |
| `sentiment` | `varchar(16)` | contract enum |
| `handoff_reason` | `varchar(32)` | contract enum |
| `missing_fields` | `jsonb` | array of `MissingField` |
| `low_confidence_fields` | `jsonb` | array of strings |
| `rolling_summary_version` | `int` | references `rolling_summary.version` |
| `created_at` | `timestamptz` | not null |
| `created_by_model` | `varchar(64)` | |

### `llm_usage_event`

`token_usage.v1` per LLM call — the cost ledger TA-010 requires.

| Column | Type | Notes |
|---|---|---|
| `id` (PK) | `bigint` | autoincrement |
| `conversation_id` | `varchar(64)` | not null |
| `turn_id` | `varchar(64)` | not null |
| `llm_call_id` | `varchar(64)` | not null, unique |
| `provider` | `varchar(32)` | |
| `model_id` | `varchar(64)` | |
| `purpose` | `varchar(32)` | `chat` \| `extraction` \| `rag_answer` \| `summarization` \| `sentiment` \| `translation` |
| `input_tokens` | `int` | |
| `cached_input_tokens` | `int` | |
| `output_tokens` | `int` | |
| `reasoning_tokens` | `int` | |
| `cost_usd` | `numeric(12,6)` | nullable |
| `latency_ms` | `int` | nullable |
| `finish_reason` | `varchar(32)` | nullable |
| `created_at` | `timestamptz` | not null |

Indices:
- `ix_llm_usage_conversation_created (conversation_id, created_at)` — per-conversation cost time-series.
- `ix_llm_usage_turn (turn_id)` — turn rollups.

### `mcp_call_event`

`mcp_tool_call.v1` audit row. One per MCP tool invocation.

| Column | Type | Notes |
|---|---|---|
| `tool_call_id` (PK) | `varchar(64)` | |
| `conversation_id` | `varchar(64)` | not null |
| `turn_id` | `varchar(64)` | not null |
| `audit_id` | `varchar(64)` | not null, unique |
| `tool_name` | `varchar(64)` | e.g. `catalog.search_hotels` |
| `tool_version` | `varchar(16)` | default `v1` |
| `args_schema_ref` | `varchar(128)` | |
| `result_schema_ref` | `varchar(128)` | |
| `args` | `jsonb` | request body |
| `result_summary` | `jsonb` | nullable |
| `result_ref` | `varchar(256)` | nullable; out-of-band store |
| `auth` | `jsonb` | `AuthPrincipal` |
| `status` | `varchar(16)` | contract enum |
| `error_code` | `varchar(64)` | nullable |
| `error_message` | `text` | nullable |
| `started_at` | `timestamptz` | not null |
| `completed_at` | `timestamptz` | nullable |
| `latency_ms` | `int` | nullable |
| `cost_usd` | `numeric(12,6)` | nullable |
| `metadata` | `jsonb` | nullable |

Indices:
- `ix_mcp_call_conversation_started (conversation_id, started_at)` — per-conversation audit timeline.
- `ix_mcp_call_tool_name (tool_name)` — RED metric drilldown.

### `customer_profile_snapshot`

Read-mostly cache of `customer_profile.v1`. Agent API reads this for
prompt context; sync direction is owned by TA-016.

| Column | Type | Notes |
|---|---|---|
| `customer_id` (PK) | `varchar(64)` | |
| `payload` | `jsonb` | full `customer_profile.v1` body |
| `snapshot_taken_at` | `timestamptz` | when Agent API last refreshed |
| `source_updated_at` | `timestamptz` | `customer_profile.updated_at` at snapshot time |
| `redacted` | `bool` | mirrors contract |

Indices: `ix_customer_profile_snapshot_taken_at (snapshot_taken_at)`.

## Foreign-key sketch

```
conversation (1) ──< turn (1) ──< message_content
              │           │
              │           └──< extracted_fact_row
              │
              ├──< extracted_fact_row     (conversation-level facts)
              ├──< rolling_summary
              └──── conversation_summary  (1:1)

(loose refs — not enforced as FKs in baseline)
conversation.trip_intent_id ⇢ extracted_fact_row.trip_intent_id
extracted_fact_row.superseded_by_id ⇢ extracted_fact_row.id
llm_usage_event.{conversation,turn}_id ⇢ {conversation,turn}
mcp_call_event.{conversation,turn}_id  ⇢ {conversation,turn}
customer_profile_snapshot.customer_id  ⇢ external source-of-truth (TA-016)
```

`llm_usage_event` and `mcp_call_event` deliberately omit FKs to keep
the cost / audit ledgers writeable even if the parent rows have been
archived / redacted.

## Time-range query plan

The three time-indexed columns each cover a documented access pattern:

- `message_content.created_at` — replay a conversation for the Human
  Agent UI.
- `extracted_fact_row.created_at` — fact-history audit.
- `llm_usage_event.created_at` + `(conversation_id, created_at)` — per-conversation cost time-series for TA-010 dashboards.

## Cross-reference to TA-002 contracts

| Table | Contract source-of-truth |
|---|---|
| `conversation` | `conversation_event.json#/$defs/Conversation` |
| `turn`, `message_content` | `conversation_event.json#/$defs/ConversationEvent` |
| `extracted_fact_row` | `extracted_fact.json#/$defs/ExtractedFact` |
| `rolling_summary` | `summary.json#/$defs/RollingSummary` |
| `conversation_summary` | `summary.json#/$defs/ConversationSummary` |
| `llm_usage_event` | `observability.json#/$defs/TokenUsage` |
| `mcp_call_event` | `mcp_tool_call.json` |
| `customer_profile_snapshot` | `customer_profile.json` |

## Open questions

- Should `extracted_fact_row.value` be Postgres `JSONB` with a GIN index
  on the inner shape? Deferred until the query pattern emerges (TA-016).
- Are `llm_usage_event` and `mcp_call_event` candidates for partitioning
  by `created_at`? Probably yes once we have volume estimates.
- Auto-generated vs hand-rolled future migrations. Recommendation:
  hand-rolled for the first three minors so reviewers see real diffs;
  switch to autogenerate once the schema stabilizes.
