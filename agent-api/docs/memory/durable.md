# Durable Memory (Postgres `agent_db`)

Status: **Design proposal under TA-016.** This is a schema sketch — TA-003 produces the actual Alembic migration.

Owner: TA-016 specifies; TA-003 implements via Alembic.

## Database

- `agent_db` on the shared Postgres instance. **`catalog_db` is off-limits** (ADR-0001).
- Schema name: `agent` (everything below lives under that schema).
- Timestamps: `timestamptz` (UTC).
- Identifiers: UUID v4 unless cited otherwise.
- Every aggregate table carries a `schema_version` text column whose value matches the corresponding TA-002 contract `schema_version` literal. This lets us evolve safely under TA-002's versioning rules (`<family>.vN`).

## Conventions

- **`customer_ref`** (text, opaque) — Agent API never owns customer identity. `customer_ref` mirrors the value returned by the Catalog MCP profile-read tool and is treated as opaque. No FK to a local customers table because we don't own one.
- **JSONB columns** are used wherever a TA-002 contract carries a deep nested shape (e.g., `text_jsonb` for the structured summary body). Bare scalars stay typed.
- **Soft delete** is NOT used. Deletion cascades hard, per `privacy-retention.md`.
- **Indices** are listed under each table.

## Tables

### `agent.conversation`

Cites `conversation_event.v1#/$defs/Conversation`.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID PK | `conversation_id` on the wire. |
| `schema_version` | text NOT NULL CHECK `schema_version='conversation.v1'` | TA-002 routing key. |
| `customer_ref` | text NULL | Opaque Catalog customer id. Null until known (anonymous start allowed). |
| `trip_intent_id` | UUID NULL | FK to a future `trip_intent` row if we promote intent into its own table. For now the intent lives as the union of `extracted_fact_row` rows. |
| `channel` | text NOT NULL DEFAULT `'web_widget'` | Matches `Conversation.channel`. |
| `primary_language` | text NOT NULL DEFAULT `'en'` | BCP-47. |
| `status` | text NOT NULL | Mirrors `trip_intent.v1#/$defs/TripIntentStatus` for the lifecycle of the conversation's intent. Also used for `closed_by_timeout`. |
| `started_at` | timestamptz NOT NULL | |
| `last_event_at` | timestamptz NOT NULL | |
| `ended_at` | timestamptz NULL | |
| `turn_count` | int NOT NULL DEFAULT 0 | Materialized counter, recomputed at close. |
| `total_tokens` | int NOT NULL DEFAULT 0 | Materialized counter, derived from `llm_usage_event`. |

Indices: PK; `(customer_ref, started_at desc)`; partial index `WHERE ended_at IS NULL` for "active conversations" queries.

### `agent.turn`

One row per turn. The full ordered event stream cites `conversation_event.v1`.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID PK | `turn_id`. |
| `conversation_fk` | UUID NOT NULL REFERENCES `conversation(id)` ON DELETE CASCADE | |
| `sequence` | int NOT NULL | Monotonic per conversation. |
| `role` | text NOT NULL | `user|assistant|system|tool|human_agent`. |
| `created_at` | timestamptz NOT NULL | |
| `latency_ms` | int NULL | For assistant turns. |
| `token_usage_jsonb` | jsonb NULL | One `turn_observability.v1` aggregate. Cites `observability.v1#/$defs/TurnObservability`. |
| `trace_id` | text NULL | For join with logging/tracing. |

Indices: PK; `(conversation_fk, sequence)` UNIQUE; `(conversation_fk, created_at)`.

### `agent.message_content`

Separated from `turn` so we can apply different retention windows (TA-011) — typically shorter for raw user text than for the metadata in `turn`.

| Column | Type | Notes |
| --- | --- | --- |
| `turn_fk` | UUID PK REFERENCES `turn(id)` ON DELETE CASCADE | 1:1 with `turn`. |
| `raw_text` | text NULL | Original user/assistant text. PII-bearing for `role='user'`. Nullable so we can scrub without losing the turn metadata. |
| `normalized_text_en` | text NULL | Canonical English projection per TA-002 rule #3 (multilingual = original + normalized). |
| `language_detected` | text NULL | BCP-47. Cites `extracted_fact.v1#/$defs/Language.detected`. |
| `language_original_text_kept` | boolean NOT NULL DEFAULT true | False after redaction passes. |
| `redaction_applied` | boolean NOT NULL DEFAULT false | |
| `redaction_reason` | text NULL | `pii_scrub`, `consent_withdrawn`, `retention_window`, etc. |
| `redacted_at` | timestamptz NULL | |

Indices: PK; `(turn_fk)`.

### `agent.extracted_fact_row`

One row per extracted slot, immutable. The current `trip_intent.v1` is the projection of "latest non-superseded fact per `slot_path`".

Cites `extracted_fact.v1` (envelope) and `trip_intent.v1` (the slot paths).

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID PK | |
| `conversation_fk` | UUID NOT NULL REFERENCES `conversation(id)` ON DELETE CASCADE | |
| `turn_fk` | UUID NOT NULL REFERENCES `turn(id)` ON DELETE CASCADE | The turn that produced the fact. |
| `slot_path` | text NOT NULL | E.g., `TripIntent.budget.amount_max`, `CustomerProfile.given_name`. |
| `target_aggregate` | text NOT NULL | `trip_intent` or `customer_profile` (routes to the right consumer). |
| `value_jsonb` | jsonb NOT NULL | Raw extracted value. Shape is `slot_path`-dependent (`Budget`, `DateRange`, etc.). |
| `confidence` | numeric(4,3) NOT NULL CHECK `confidence BETWEEN 0 AND 1` | Cites `extracted_fact.v1#/$defs/ExtractedFact.confidence`. |
| `source` | text NOT NULL | `utterance|inferred|catalog|provider|agent|system_default`. Cites `extracted_fact.v1#/$defs/FactSource`. |
| `provenance_jsonb` | jsonb NOT NULL | Full `Provenance` payload. |
| `language_jsonb` | jsonb NULL | Full `Language` payload (detected, normalized_to, original_text). |
| `is_user_confirmed` | boolean NOT NULL DEFAULT false | |
| `superseded_by` | UUID NULL REFERENCES `extracted_fact_row(id)` | Latest-fact projection uses `superseded_by IS NULL`. |
| `created_at` | timestamptz NOT NULL | |

Indices: PK; `(conversation_fk, slot_path, created_at desc)`; partial `(conversation_fk, slot_path) WHERE superseded_by IS NULL`.

### `agent.rolling_summary`

Cites `summary.v1#/$defs/RollingSummary`.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID PK | |
| `conversation_fk` | UUID NOT NULL REFERENCES `conversation(id)` ON DELETE CASCADE | |
| `schema_version` | text NOT NULL CHECK `schema_version='rolling_summary.v1'` | |
| `version` | int NOT NULL CHECK `version >= 1` | Monotonic per conversation. |
| `source_range_from_turn_id` | UUID NOT NULL | Cites `summary.v1#/$defs/TurnRange.from_turn_id`. |
| `source_range_to_turn_id` | UUID NOT NULL | |
| `source_range_from_sequence` | int NOT NULL | |
| `source_range_to_sequence` | int NOT NULL | |
| `text_jsonb` | jsonb NOT NULL | Structured summary body: `{text, open_questions[], known_constraints[]}`. Stored as JSONB rather than a single string so the prompt can render selected sections. |
| `text_language` | text NOT NULL DEFAULT `'en'` | |
| `text_original_language` | text NULL | |
| `created_at` | timestamptz NOT NULL | |
| `created_by_model` | text NULL | |
| `token_count` | int NULL CHECK `token_count >= 0` | |

Indices: PK; `(conversation_fk, version)` UNIQUE.

### `agent.conversation_summary`

Cites `summary.v1#/$defs/ConversationSummary`. Written exactly once when the conversation reaches `summarized` or `handed_off`.

| Column | Type | Notes |
| --- | --- | --- |
| `conversation_fk` | UUID PK REFERENCES `conversation(id)` ON DELETE CASCADE | 1:1 with conversation. |
| `schema_version` | text NOT NULL CHECK `schema_version='conversation_summary.v1'` | |
| `trip_intent_id` | UUID NULL | |
| `customer_ref` | text NULL | Snapshot of `conversation.customer_ref` at close (some customers self-identify mid-conversation). |
| `recap_text` | text NOT NULL | |
| `recap_language` | text NOT NULL DEFAULT `'en'` | |
| `urgency` | text NULL | `trip_intent.v1#/$defs/Urgency`. |
| `sentiment` | text NULL | `trip_intent.v1#/$defs/Sentiment`. |
| `handoff_reason` | text NULL | `summary.v1#/$defs/HandoffReason`. |
| `missing_fields_jsonb` | jsonb NULL | Array of `MissingField`. |
| `low_confidence_fields_jsonb` | jsonb NULL | |
| `rolling_summary_version` | int NULL | |
| `created_at` | timestamptz NOT NULL | |
| `created_by_model` | text NULL | |

### `agent.llm_usage_event`

Per-LLM-call ledger. Cites `observability.v1#/$defs/TokenUsage` and the schema sketch in `docs/observability/cost-controls.md`.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID PK | |
| `conversation_fk` | UUID NOT NULL REFERENCES `conversation(id)` ON DELETE CASCADE | |
| `turn_fk` | UUID NOT NULL REFERENCES `turn(id)` ON DELETE CASCADE | |
| `llm_call_id` | UUID NOT NULL | Matches log/trace ids. |
| `provider` | text NOT NULL | |
| `model_id` | text NOT NULL | |
| `purpose` | text NOT NULL | `chat|extraction|rag_answer|summarization|sentiment|translation`. |
| `tokens_input` | int NOT NULL DEFAULT 0 CHECK `>= 0` | |
| `tokens_cached_input` | int NOT NULL DEFAULT 0 CHECK `>= 0` | |
| `tokens_output` | int NOT NULL DEFAULT 0 CHECK `>= 0` | |
| `tokens_reasoning` | int NOT NULL DEFAULT 0 CHECK `>= 0` | |
| `cost_usd_estimate` | numeric(12,6) NOT NULL DEFAULT 0 | |
| `price_table_version` | text NOT NULL | For re-pricing. |
| `latency_ms` | int NULL | |
| `outcome` | text NOT NULL | `ok|error|refused|fallback`. |
| `created_at` | timestamptz NOT NULL | |

Indices: PK; `(conversation_fk, created_at)`; `(model_id, created_at)`.

### `agent.mcp_call_event`

One row per completed MCP tool invocation. Cites `mcp_tool_call.v1`.

| Column | Type | Notes |
| --- | --- | --- |
| `tool_call_id` | UUID PK | |
| `conversation_fk` | UUID NOT NULL REFERENCES `conversation(id)` ON DELETE CASCADE | |
| `turn_fk` | UUID NOT NULL REFERENCES `turn(id)` ON DELETE CASCADE | |
| `schema_version` | text NOT NULL CHECK `schema_version='mcp_tool_call.v1'` | |
| `audit_id` | text NOT NULL | Catalog-side audit join key. |
| `tool_name` | text NOT NULL | |
| `tool_version` | text NOT NULL DEFAULT `'v1'` | |
| `args_schema_ref` | text NOT NULL | |
| `result_schema_ref` | text NULL | |
| `args_jsonb` | jsonb NOT NULL | |
| `result_summary_jsonb` | jsonb NULL | Compact projection. Raw provider payload lives behind a `result_ref`. |
| `result_ref` | text NULL | |
| `auth_principal_kind` | text NOT NULL | `service|customer|agent`. |
| `auth_principal_id` | text NOT NULL | |
| `auth_scopes` | text[] NULL | |
| `status` | text NOT NULL | `succeeded|failed|timed_out|denied|rate_limited|partial`. |
| `error_code` | text NULL | |
| `error_message` | text NULL | |
| `error_retriable` | boolean NULL | |
| `started_at` | timestamptz NOT NULL | |
| `completed_at` | timestamptz NULL | |
| `latency_ms` | int NULL CHECK `>= 0` | |
| `token_usage_jsonb` | jsonb NULL | If the tool itself uses an LLM internally. Cites `observability.v1#/$defs/TokenUsage`. |
| `cost_usd` | numeric(12,6) NULL CHECK `>= 0` | |

Indices: PK; `(conversation_fk, started_at)`; `(tool_name, started_at)`; `(audit_id)`.

### `agent.customer_profile_snapshot`

Read-mostly cache of the Catalog-authoritative profile. Cites `customer_profile.v1`. Sync mechanics in `customer-profile-sync.md`.

| Column | Type | Notes |
| --- | --- | --- |
| `customer_ref` | text PK | Opaque Catalog customer id. |
| `schema_version` | text NOT NULL CHECK `schema_version='customer_profile.v1'` | |
| `payload_jsonb` | jsonb NOT NULL | Full `customer_profile.v1` aggregate. |
| `synced_at` | timestamptz NOT NULL | When we last refreshed from Catalog. |
| `sync_source_mcp_call_id` | UUID NULL REFERENCES `mcp_call_event(tool_call_id)` | Audit join — which MCP call produced this snapshot. |
| `catalog_version` | text NULL | If Catalog returns a profile-level version/etag. |
| `is_stale` | boolean NOT NULL DEFAULT false | Set true if a Catalog-side change event arrived but a refresh has not yet run. |
| `created_at` | timestamptz NOT NULL | |
| `updated_at` | timestamptz NOT NULL | |

Indices: PK; `(synced_at)` for the refresh sweeper.

Refresh policy: see `customer-profile-sync.md`.

### `agent.consent_grant`

Per-customer, per-scope. **Postgres only — never cached in Redis.** Cites `customer_profile.v1#/$defs/ConsentRecord`.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | UUID PK | |
| `customer_ref` | text NOT NULL | |
| `scope` | text NOT NULL | `store_profile|store_conversation|marketing|share_with_human_agent|llm_processing`. Cites `customer_profile.v1#/$defs/ConsentScope`. |
| `granted` | boolean NOT NULL | False = explicit withdrawal. |
| `granted_at` | timestamptz NOT NULL | |
| `expires_at` | timestamptz NULL | |
| `withdrawn_at` | timestamptz NULL | When `granted=false` succeeded an earlier `granted=true`. |
| `source` | text NOT NULL | `conversation|admin|customer_portal|catalog_sync`. |
| `source_conversation_fk` | UUID NULL REFERENCES `conversation(id)` ON DELETE SET NULL | We retain consent history even if the originating conversation is deleted. |
| `source_turn_id` | UUID NULL | |

Indices: PK; `(customer_ref, scope, granted_at desc)`; partial index `(customer_ref, scope) WHERE withdrawn_at IS NULL` for "active grants" queries.

**Note on cascade:** Consent rows survive conversation deletion (`ON DELETE SET NULL` on `source_conversation_fk`) because they are the legal record. TA-011 governs the actual deletion policy.

## Foreign-key map (cascade hot paths)

```
conversation (PK conversation.id)
   └── turn (FK conversation_fk)                       ON DELETE CASCADE
   │      └── message_content (FK turn_fk)              ON DELETE CASCADE
   │      └── extracted_fact_row (FK turn_fk)           ON DELETE CASCADE
   │      └── llm_usage_event (FK turn_fk)              ON DELETE CASCADE
   │      └── mcp_call_event (FK turn_fk)               ON DELETE CASCADE
   └── extracted_fact_row (FK conversation_fk)          ON DELETE CASCADE
   └── rolling_summary (FK conversation_fk)             ON DELETE CASCADE
   └── conversation_summary (FK conversation_fk)        ON DELETE CASCADE
   └── llm_usage_event (FK conversation_fk)             ON DELETE CASCADE
   └── mcp_call_event (FK conversation_fk)              ON DELETE CASCADE
   └── consent_grant (FK source_conversation_fk)        ON DELETE SET NULL

customer_profile_snapshot                                no FK to conversation
consent_grant                                            no FK to customer_profile_snapshot
```

Deleting a `conversation` cascades to all conversation-scoped data. The customer-profile snapshot is keyed by `customer_ref` and survives, because it is a cache, not customer-owned PII managed by Agent API — the authoritative copy lives in Catalog (ADR-0001). For customer-initiated deletion across both services, see `privacy-retention.md`.

## What TA-003 must implement from this sketch

- One Alembic migration creating the schema above.
- Repositories per table; the `intent_draft` projection query (latest fact per `slot_path` where `superseded_by IS NULL`).
- The cold-miss rebuild queries listed in `short-term.md`.
- A summarizer service interface that produces `rolling_summary.v1` and `conversation_summary.v1` per `summarization.md`.

## What this sketch deliberately leaves open

- Partitioning strategy on `turn` / `llm_usage_event` (by month? by `conversation_fk` range?) — defer to TA-003 once we have traffic estimates.
- A canonical `trip_intent` table vs. always projecting from `extracted_fact_row`. Current proposal: project at read time; if hot-path queries get slow, add a materialized `trip_intent` row updated on close.
- Whether `consent_grant` belongs in `agent_db` or a shared identity service. Current proposal: keep it in `agent_db` because Agent API is the one that hears the consent grant on the wire. Catalog can mirror via the same MCP-or-event path used for preference writeback.
