# Shared Contracts — Tour Agent

Status: **DRAFT proposal under TA-002.** Nothing in this directory is adopted yet. Service code MUST NOT import these modules until the proposal is accepted and the canonical shared package is created.

Owner: TA-002 (Shared Contracts And Schemas). Wave: initial cross-service contracts.

## What lives here

This directory is a proposal-only space. Two parallel surfaces describe the same shapes:

- `pydantic/` — Pydantic v2 sketches (Python). Source-of-truth for Agent API extraction and validation.
- `json-schema/` — Draft-2020-12 JSON schemas. Source-of-truth for Chat Widget (TypeScript) and Travel Catalog (Django/DRF) — anything that needs cross-language validation or codegen.

Both surfaces are kept in sync by hand for now. A future TA-002 follow-up will generate one from the other (Pydantic → JSON Schema is the cheaper direction).

## Contract families (this wave)

| Family | Pydantic | JSON Schema | Purpose |
| --- | --- | --- | --- |
| Extracted Fact envelope | `extracted_fact.py` | `extracted_fact.json` | Wraps every slot value with value/confidence/source/provenance/language. |
| Customer Profile | `customer_profile.py` | `customer_profile.json` | Durable, multi-trip customer record (identity, persistent preferences, needs, consent). |
| Trip Intent | `trip_intent.py` | `trip_intent.json` | Per-conversation, ephemeral trip request (destination, dates, party, budget, preferences, constraints, urgency). |
| Conversation Event | `conversation_event.py` | `conversation_event.json` | Per-turn / sub-turn record + SSE payload. |
| Catalog Search / Offer | `catalog.py` | `catalog.json` | Normalized hotel/flight search request and offer surface. |
| MCP Tool Call | `mcp_tool_call.py` | `mcp_tool_call.json` | Audit record for every Agent → Catalog MCP invocation. |
| Summary | `summary.py` | `summary.json` | Rolling and terminal conversation summaries. |
| Observability | `observability.py` | `observability.json` | Token usage and per-turn observability aggregate. |

## Naming and versioning convention

- Schema id: `<snake_case_family>.v<major>` (e.g. `trip_intent.v1`, `catalog_offer.v1`, `token_usage.v1`).
- Every aggregate carries a literal `schema_version` field set to its id. This lets consumers route based on the wire value without inspecting the URL.
- Files: `pydantic/<family>.py`, `json-schema/<family>.json`.
- JSON Schema `$id`: `https://travel-agent.ozelen.dev/contracts/<family>.v<major>.json`. The host segment is illustrative — the canonical base URL is owned by TA-001 once published.
- Versioning rules:
  - **Patch (no field change):** documentation only — same id.
  - **Minor (additive):** new optional field — same id, no major bump. Consumers must ignore unknown fields.
  - **Major (breaking):** new file + new `.vN+1` id. Both versions live side-by-side until all consumers migrate.
- Enums are extensible: consumers must treat unknown enum values as `other` / log + skip, never crash.

## Schema lifecycle

```
proposal  →  adopted  →  deprecated  →  removed
  (here)     (shared      (replaced       (after N
              package)     by .vN+1)       deprecation period)
```

- **Proposal** (current): lives here, no service depends on it. Open questions tracked in `open-questions.md`. Reviewable as one diff.
- **Adopted**: moved into a shared Python package (`packages/contracts` or similar — TA-001 owns the layout). Generated JSON Schemas published to a versioned URL. Agent API, Travel Catalog, and Chat Widget depend on the published artifacts only.
- **Deprecated**: a `.vN+1` exists, the `.vN` is marked deprecated in its docstring, and consumers are migrating.
- **Removed**: deletion after deprecation window (TBD — open question).

## Who consumes what

| Consumer | Reads | Writes |
| --- | --- | --- |
| **Chat Widget** (React/TS) | `conversation_event.v1` (via SSE), `conversation_summary.v1`, `catalog_offer.v1` (display only) | User message text + locale on initial REST call. |
| **Agent API** (FastAPI/LangGraph) | All. Owns the LangGraph state shape. | `conversation_event.v1`, `rolling_summary.v1`, `conversation_summary.v1`, `trip_intent.v1`, `customer_profile.v1` (updates only after user confirmation), `mcp_tool_call.v1`, `token_usage.v1`. |
| **Travel Catalog** (Django) | `catalog_search.v1` requests, `customer_profile.v1` (read-only personalisation), `trip_intent.v1` (read-only for quote request). | `catalog_offer.v1`, `catalog_search.v1` responses, `mcp_tool_call.v1` audit echoes. Raw provider payloads stay behind the catalog boundary. |
| **Data Ingestion** (Celery) | None directly from this contract set — ingestion writes into Catalog domain tables. | n/a (raw provider data only; never exposes provider shapes here). |
| **Human Agent UI** | `conversation_event.v1`, `conversation_summary.v1`, `rolling_summary.v1`, `trip_intent.v1`, `customer_profile.v1`, `mcp_tool_call.v1`, `turn_observability.v1`. | Edits to `customer_profile.v1` and `trip_intent.v1` (with `source = agent`). |
| **Observability pipeline** | `conversation_event.v1`, `mcp_tool_call.v1`, `token_usage.v1`, `turn_observability.v1`. | Aggregated metrics, not on these contracts — owned by TA-010. |

## Design rules baked into these schemas

1. **Customer Profile is separate from Trip Intent.** Durable preferences and identity never live inside a trip request; trip-scoped overrides live in `TripPreferences` / `TripConstraints`.
2. **Every extracted fact carries an envelope.** `ExtractedFact[T]` is mandatory for any value extracted from user text or inferred by the LLM — `value`, `confidence`, `source`, `provenance`, `language`, `is_user_confirmed`.
3. **Multilingual = original + normalized.** User text is preserved verbatim on `Language.original_text` with the detected BCP-47 tag; slot values are normalized into a single canonical language (default `en`).
4. **Raw provider data does not leak.** `ProviderMeta` is opaque to consumers outside Travel Catalog; raw payloads are stored via a reference, not inline.
5. **Cache vs. live is explicit.** `Price.is_indicative` + `Freshness.source_kind` let the UI refuse to present stale prices as guaranteed (per the MVP Functional Requirements).
6. **Every tool call is auditable.** `McpToolCall` carries `audit_id`, `auth`, `args_schema_ref`, `latency_ms`, `token_usage`, `cost_usd` for end-to-end trace joins.
7. **Token accounting is per-event AND per-turn.** Events carry `TokenUsage`; `TurnObservability` aggregates for fast UI/cost queries.
8. **Consent is first-class.** `CustomerProfile.consents[]` records scoped grants with timestamps and source turn ids; writes to durable preferences require `store_profile` consent.

## What this wave does NOT cover

The following are explicitly out-of-scope for TA-002 and will be picked up by other work items:

- Persistence schemas / migrations (a separate work item — these contracts intentionally do not lock DB layout).
- RAG evidence / citation metadata (deferred to the RAG-focused work item; the skill lists it as a required family but it depends on the chosen retrieval stack).
- SSE wire framing (event delimiters, retry semantics) — Agent API implementation work item.
- Provider adapters and raw provider shapes — Travel Catalog / Data Ingestion work.
- Observability pipeline (shipping, storage, alerting) — TA-010.
- Test fixtures and golden examples — TA-013.

## Backward-compatibility assumptions

Restated here so consumers of this proposal can pin against the fixtures in `examples/` with confidence. Full detail in `examples/README.md`.

- **Additive-minor (no new file).** New optional field on an existing schema is a minor change; `schema_version` literal does not move. Consumers MUST ignore unknown fields. Existing `valid/` fixtures keep validating across minors.
- **Breaking = new major file.** Removing, renaming, retyping, or tightening `required` produces a new `<family>.v<N+1>.json` plus a new `schema_version` literal. The `.vN` schema and its fixtures freeze.
- **Deprecation window.** `.vN` enters `deprecated` for at least one wave once `.vN+1` ships; both versions are maintained side-by-side. Window length is open (see `open-questions.md`).
- **Enum extensibility.** Adding an enum value is additive for writers but defensive for readers — unknown enum values are treated as `other` / logged + skipped, never crash. No major bump.
- **Schema-version literal is the routing key.** Consumers route on the wire value of `schema_version`, not on URL or HTTP header.

## Validation rules summary

Schema-enforced rules every writer MUST satisfy (full counter-examples in `examples/invalid/<family>/WHY.md`):

- **Required fields per family.** See each schema's `required` array. Highlights: `customer_profile` requires `schema_version`, `customer_id`, `created_at`, `updated_at`; `trip_intent` requires `status`; `mcp_tool_call` requires `audit_id` AND `auth`; `turn_observability` requires `token_usage_total` with `model_id`. → `invalid/customer_profile/`, `invalid/mcp_tool_call/`, `invalid/observability/`.
- **`schema_version` is `const`.** Every aggregate carries an exact literal (e.g. `trip_intent.v1`, `catalog_offer.v1`). Wrong literal = wire-routing fails. → `invalid/customer_profile/wrong_schema_version.json`, `invalid/catalog/search_request_wrong_schema_version.json`, `invalid/observability/wrong_schema_version.json`.
- **Envelope on every extracted fact.** `ExtractedFact` requires `value`, `confidence`, `source`, `provenance`. Bare scalars are rejected. → `invalid/extracted_fact/`, `invalid/customer_profile/raw_value_no_envelope.json`.
- **Bounded enums.** `FactSource`, `EventType`, `TripIntentStatus`, `ToolCallStatus`, `HandoffReason`, etc. are closed sets for writers. Readers tolerate unknowns. → `invalid/extracted_fact/bad_source_enum.json`, `invalid/conversation_event/bad_event_type.json`, `invalid/trip_intent/bad_status_enum.json`, `invalid/mcp_tool_call/bad_status_enum.json`, `invalid/summary/terminal_bad_handoff_reason.json`.
- **Numeric ranges.** `ExtractedFact.confidence ∈ [0, 1]`; `TokenUsage.*_tokens ≥ 0`; `RollingSummary.version ≥ 1`; hotel rating `[0, 5]`; hotel class `[1, 5]`. → `invalid/trip_intent/confidence_out_of_range.json`, `invalid/observability/negative_tokens.json`, `invalid/summary/rolling_version_zero.json`.
- **Provider attribution mandatory on offers.** `CatalogOffer.provider_meta` required; `ProviderMeta.provider` + `provider_offer_id` required. Raw payloads via `raw_payload_ref` only. → `invalid/catalog/offer_missing_provider_meta.json`, `invalid/catalog/offer_provider_meta_incomplete.json`.
- **Freshness explicit on responses.** `CatalogSearchResponse.served_from` ∈ `{live, cache, mixed}` required; `Freshness.source_kind` required on every offer. → `invalid/catalog/search_response_missing_served_from.json`.
- **Consent records timestamped.** `ConsentRecord` requires `scope`, `granted`, `granted_at`. → `invalid/customer_profile/consent_missing_granted_at.json`.
- **Turn ranges fully ordered.** `TurnRange` requires both `from_turn_id`/`to_turn_id` AND `from_sequence`/`to_sequence`. → `invalid/summary/rolling_source_range_missing_from_sequence.json`.

Rules documented but NOT YET schema-enforced (open follow-ups, see `examples/README.md`):

- Inner-shape validation of `ExtractedFact.value` per slot (e.g. `Budget` shape) — Pydantic enforces; JSON Schema does not.
- Mandatory language envelope on user message text (README rule #3).
- Referential integrity from `RollingSummary.source_range.*_turn_id` to real turns.
- Closing `ProviderMeta` to `additionalProperties: false` to fully lock raw-payload leakage.

## Examples

Fixture set lives in `examples/` — see `examples/README.md` for the file index, the validation harness, and the storyline used for the valid set.

## Open questions

See `open-questions.md`. Acceptance of this proposal is blocked on resolving the required-fields, PII/consent, and multilingual storage questions there.
