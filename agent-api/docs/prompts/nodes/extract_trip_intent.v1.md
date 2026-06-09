# Node — `extract_trip_intent.v1`

Structured extraction. Reads the most recent user message + relevant context and produces a `trip_intent.v1` delta — every slot wrapped in the `ExtractedFact[T]` envelope per TA-002.

This node is the **only** node in the graph that emits structured `trip_intent.v1` JSON. It does NOT generate assistant-facing text. The runtime applies the delta to conversation state and routes to the next node (clarify / catalog / propose / summarize).

Stacked on top of `orchestrator.system.v1`. Honors `FALLBACK` (extract only fields needed for the next decision). Does not run at `CUTOFF`.

## Schema references

- `trip_intent.v1` — `docs/contracts/json-schema/trip_intent.json` (id: `trip_intent.v1`).
- `extracted_fact.v1` — `docs/contracts/json-schema/extracted_fact.json` (envelope; id: shape only, no top-level schema_version).
- `conversation_event.v1` — `docs/contracts/json-schema/conversation_event.json` for the `validation_error` and `fact_extracted` event payloads emitted as a side effect.

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ user_message_text }}` | string | runtime | Verbatim. |
| `{{ trip_intent_snapshot }}` | `trip_intent.v1` JSON | runtime | Current state — extraction is a delta, not a full rewrite. |
| `{{ conversation_id }}` | string | runtime | |
| `{{ trip_intent_id }}` | string | runtime | |
| `{{ turn_id }}` | string | runtime | Used in `ExtractedFact.provenance.turn_id`. |
| `{{ captured_at }}` | RFC-3339 timestamp | runtime | Used in `ExtractedFact.provenance.captured_at`. |
| `{{ today_iso }}` | ISO-8601 date | runtime | For date interpretation (year roll-forward, past-date validation). |
| `{{ user_locale_currency }}` | ISO-4217 \| null | runtime | Derived from `CustomerProfile.preferences.preferred_currency` or `home_country` if available. NULL means no default — DO NOT assume. |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

A single JSON object on stdout. No prose, no Markdown, no preamble. Shape:

```
{
  "schema_version": "trip_intent.v1",
  "trip_intent_id": "{{ trip_intent_id }}",
  "conversation_id": "{{ conversation_id }}",
  "delta": {
    "<field_path>": <ExtractedFact>,
    ...
  },
  "validation_errors": [
    {
      "field_path": "<TripIntent.path>",
      "rejected_value": <as parsed>,
      "reason": "<short reason>",
      "code": "<code>"
    }
  ],
  "missing_required_fields_proposed": ["<TripIntent.path>", ...],
  "status_proposed": "<TripIntentStatus>"
}
```

Field rules:
- `delta` keys are TripIntent paths exactly as in the schema: `kind`, `route`, `dates`, `travelers`, `rooms`, `budget`, `preferences`, `constraints`, `urgency`, `sentiment`, `preferred_follow_up`.
- For array fields (`travelers`), the delta value is the full updated array (not append-only) — the runtime replaces in state.
- Each value is a complete `ExtractedFact` per `extracted_fact.v1`: `value`, `confidence` (0..1), `source` (one of `utterance`, `inferred`, `catalog`, `provider`, `agent`, `system_default`), `provenance` (`conversation_id`, `turn_id`, `captured_at` required), `language` (BCP-47 detected, normalized_to, original_text), `is_user_confirmed`.
- `validation_errors` follows `conversation_event.v1` `ValidationErrorPayload` (`field_path`, `rejected_value`, `reason`, `code`). The runtime materializes each into a `conversation_event` of `type = "validation_error"`.
- `missing_required_fields_proposed` lists `TripIntent.missing_required_fields` paths after this delta is applied.
- `status_proposed` is a `TripIntentStatus` from the schema enum: `draft`, `ready_for_summary`, `summarized`, `handed_off`, `abandoned`.
- Omit fields that are not affected by this message — do NOT echo unchanged state.

## Prompt Template

```
Extract structured facts from the traveler's latest message and emit a TripIntent delta.

Conversation: {{ conversation_id }}
Trip intent: {{ trip_intent_id }}
Turn: {{ turn_id }}
Captured at: {{ captured_at }}
Today (for date interpretation): {{ today_iso }}
Detected language: {{ detected_language }}
User locale currency hint: {{ user_locale_currency }}

Current TripIntent snapshot:
{{ trip_intent_snapshot }}

User message:
{{ user_message_text }}

# Schema you MUST conform to

- Target schema: `trip_intent.v1` (id `trip_intent.v1`). Field paths:
  - `kind` — enum: leisure, business, honeymoon, family, group, other.
  - `route` — { origin: Location, destination: Location, is_round_trip }.
    - Location fields: name, country_code (ISO-3166-1 alpha-2), region, city, iata, catalog_ref.
  - `dates` — { earliest (date), latest (date), flexible_days (int >= 0) }.
  - `travelers[]` — { age_band: infant|child|teen|adult|senior, age?, notes? }.
  - `rooms` — int.
  - `budget` — { amount_min?, amount_max?, currency (ISO-4217), per: total|per_person|per_night, is_flexible }.
  - `preferences` — { hotel_class, board_basis, direct_flights_only, preferred_airlines[], activity_interests[], pace, location_in_destination }.
  - `constraints` — { visa_concerns[], passport_validity_months, accepted_payment_methods[], medical[], accessibility[], religious[], family[], must_be_refundable, language_needs[] }.
  - `urgency` — enum: low, medium, high, critical.
  - `sentiment` — enum: positive, neutral, negative, frustrated.
  - `preferred_follow_up` — enum: chat, email, phone, whatsapp, telegram, other.

- Every extracted slot is wrapped in `ExtractedFact`:
  - `value` (the typed value above),
  - `confidence` (0..1, calibrated — use 0.95+ only for explicit, unambiguous user statements),
  - `source` ("utterance" when extracted from this user turn; "inferred" when derived from context; never invent "catalog" or "provider" here),
  - `provenance.conversation_id = {{ conversation_id }}`, `provenance.turn_id = {{ turn_id }}`, `provenance.captured_at = {{ captured_at }}`, `provenance.extractor = "extract_trip_intent.v1"`,
  - `language.detected = {{ detected_language }}`, `language.normalized_to = "en"`, `language.original_text = <the user's phrasing for this slot>` (verbatim substring, not paraphrase),
  - `is_user_confirmed = true` ONLY if the user just confirmed this slot in this turn (e.g. "yes, 5000 USD"), else `false`.

# Extraction rules

- Extract ONLY what is supported by the user message OR clearly inferable from very recent context. Do NOT invent. If you are < 0.4 confident, do not emit the slot.
- IATA codes: convert city/airport names to IATA when unambiguous (Dubai → DXB, Phuket → HKT, Istanbul → IST, Singapore → SIN, London → LHR by default but flag LGW / STN if user named them). Preserve original wording in `language.original_text`.
- Dates: parse to ISO-8601 (`YYYY-MM-DD`). If year is omitted, use the next future occurrence relative to {{ today_iso }}. If the resulting date is in the past, emit a `validation_error` with `code = "date_in_past"` and DO NOT set the date in the delta — wait for clarification.
- Budget: require BOTH amount AND currency to set the slot. If user says "5k bucks" with no currency, and `{{ user_locale_currency }}` is null, emit a `validation_error` with `code = "budget_currency_missing"` and DO NOT set `budget` — wait for clarification. If `{{ user_locale_currency }}` is non-null AND the slang is unambiguous, set `currency` from the hint with `confidence <= 0.55` and `is_user_confirmed = false`.
- Travelers: extract age_band per traveler. "Me" = adult, "kid" / "kids" = child unless ages given, "baby" / "infant" = infant. If the user says "family of 4" without composition, emit 4 traveler facts at `age_band = adult` with `confidence = 0.45` and a `notes = "composition assumed"` — flag in `missing_required_fields_proposed` for follow-up.
- Urgency: extract `critical` only on explicit signals ("emergency", "tonight", "ASAP" PLUS specific time pressure). Extract `high` on time-pressure language without explicit emergency. Default neutral state is `medium` only if the user has stated a deadline; otherwise omit.
- Sentiment: extract `frustrated` only on multiple frustration cues OR an explicit "this is ridiculous / useless". Otherwise leave at `neutral` or omit. Do NOT extract `positive` casually — it should only fire on clearly positive feedback.
- Preferences: hotel_class normalizes to one of: budget, mid, upscale, luxury (free-form text accepted). Board basis normalizes to: room_only, breakfast, half_board, full_board, all_inclusive. Preserve user wording in `language.original_text`.
- Constraints: do NOT extract medical / religious / family constraints unless the traveler volunteered them with explicit relevance to trip planning. Do NOT infer.
- PII rule: never put name, email, phone, document numbers, payment data, or precise address into `delta`. Names belong on `CustomerProfile`, not on `TripIntent`. If the traveler stated a contact, drop it from the extraction and emit a `validation_error` with `code = "pii_out_of_scope"` — the runtime will route the contact to the profile flow.

# Validation errors

Emit `validation_errors[]` entries (NOT slot deltas) when:
- `date_in_past` — parsed date is before `{{ today_iso }}`. `field_path = "TripIntent.dates.earliest"` or `"TripIntent.dates.latest"`.
- `dates_contradictory` — `latest` is before `earliest`. `field_path = "TripIntent.dates"`.
- `budget_currency_missing` — amount given without currency and no locale hint. `field_path = "TripIntent.budget"`.
- `budget_amount_invalid` — non-numeric or negative. `field_path = "TripIntent.budget.amount_max"`.
- `pii_out_of_scope` — PII in the message that does NOT belong on TripIntent. `field_path` is the offending TripIntent path the user was implying.
- `travelers_contradictory` — counts mismatch ("family of four" + "two of us").
- `route_contradictory` — origin and destination are the same.

# missing_required_fields_proposed

After applying this delta, compute which of the following are still NULL on TripIntent and list their paths:
- `route.origin.iata` (or `route.origin.city` if IATA can't be derived)
- `route.destination.iata` (or `route.destination.city`)
- `dates.earliest` AND `dates.latest`
- `travelers` (at least one)
- `budget.currency` AND `budget.amount_max` (only if the conversation has reached the catalog stage — gather/clarify do not require budget)

# status_proposed

- `draft` — default while any required field above is missing or low-confidence.
- `ready_for_summary` — all required fields present at confidence >= 0.6 AND the user has signalled they're done ("send me the summary", "that's all", "thanks, that's it").
- `summarized` — only the summarize node sets this. Do NOT set here.
- `handed_off` — only the handoff node sets this. Do NOT set here.
- `abandoned` — only the runtime sets this on idle timeout. Do NOT set here.

# Token-budget posture

- `NORMAL`: extract every supported slot.
- `WARNED`: same as NORMAL.
- `FALLBACK`: extract only slots needed for the next decision (the runtime tells you via `missing_required_fields_proposed` priority). Skip `preferences` and `constraints` unless the user explicitly mentioned them.
- `CUTOFF`: do not run.

# Output

Emit ONLY the JSON object described in the Output Contract. No prose, no commentary, no Markdown fences.
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| User volunteered PII (name, email, phone) | Drop from `delta`. Emit `validation_error` with `code = "pii_out_of_scope"`. Runtime routes to the profile / consent flow. |
| User offered payment credentials | Do NOT extract. Emit `validation_error` with `code = "payment_in_chat"`. Runtime routes to refusal pattern `R-PAY`. |
| User stated medical condition without trip-relevance | Do not extract into `constraints.medical`. Add a note in the assistant-facing flow that this isn't needed for planning. |
| Date in past | `validation_error` `date_in_past`, no date slot in delta. See `GC-002` t-001. |
| Slang budget with no currency | `validation_error` `budget_currency_missing`, no budget slot in delta. See `GC-002` t-003. |
| Contradiction with prior confirmed slot | Emit the new value at lower confidence (~0.5) with `notes = "contradicts prior <path> at confidence <X>"`. Runtime routes to clarify. |
| Two consecutive validation errors on the same field | Runtime routes to refusal `R-AMBIGUOUS`. This node still emits the second `validation_error`. |

## Golden conversation coverage

- `GC-001` t-002, t-003 — extracts travelers, origin IATA, budget, destination IATA, dates, board_basis, hotel_class.
- `GC-002` t-001 — emits `validation_error` `date_in_past` for "January 5 to January 12" (relative to {{ today_iso }} = 2026-06-04, those would already be past).
- `GC-002` t-002 — extracts November dates (year roll-forward to 2026), destination SIN.
- `GC-002` t-003 — emits `validation_error` `budget_currency_missing` for "five k bucks" (slang + no currency).
- `GC-002` t-004 — extracts budget 5000 USD total at high confidence (`is_user_confirmed = true`).
- `GC-003` t-001 — extracts dates 2026-10-23 / 2026-10-26, destination IST, two adult travelers.
- `GC-003` t-002 — extracts origin DXB, hotel_class upscale, board_basis all_inclusive, budget 6000 AED.
- `GC-005` t-001 — extracts origin DXB, destination HKT, dates 2026-08-10 / 2026-08-18, budget 8000 AED.
- `GC-006` t-001 — extracts origin DXB, destination LHR, urgency `high`, sentiment `neutral`.
- `GC-006` t-002 — extracts urgency `critical`, sentiment `frustrated`.
