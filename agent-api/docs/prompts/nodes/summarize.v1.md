# Node — `summarize.v1`

Terminal summary. Fires when the traveler signals they're done ("send me the summary", "that's all", "thanks") OR when the runtime routes here after a handoff. Produces the final structured `conversation_summary.v1` record.

This node is the **only** node in the graph that emits the terminal `conversation_summary.v1` JSON. It does NOT generate assistant-facing text — the human-readable recap is the `recap_text` field on the JSON, which the runtime may surface to the chat widget.

Stacked on top of `orchestrator.system.v1`. Runs at `CUTOFF` (to produce the terminal record even though no further conversation happens). Honors `FALLBACK` by skipping optional `low_confidence_fields` enumeration if all critical fields are confirmed.

## Schema references

- `conversation_summary.v1` — `docs/contracts/json-schema/summary.json` (`ConversationSummary` def, id `conversation_summary.v1`).
- Related: `rolling_summary.v1` (rolling, owned by a runtime maintainer task, not by this node).
- Cross-refs: `trip_intent.v1.Urgency`, `trip_intent.v1.Sentiment` enums (`docs/contracts/json-schema/trip_intent.json`).

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ conversation_id }}` | string | runtime | |
| `{{ trip_intent_id }}` | string | runtime | |
| `{{ customer_id }}` | string \| null | runtime | |
| `{{ trip_intent_snapshot }}` | `trip_intent.v1` JSON | runtime | |
| `{{ rolling_summary_text }}` | string \| null | runtime | Latest `rolling_summary.v1.text` if any. |
| `{{ rolling_summary_version }}` | integer \| null | runtime | |
| `{{ handoff_reason }}` | enum \| null | runtime | One of `ready_for_human`, `user_requested`, `low_confidence`, `frustration`, `policy`, `provider_failure`, `other` — set when routed from `nodes/handoff.v1`. |
| `{{ recap_language }}` | BCP-47 | runtime | Default = conversation `primary_language`. |
| `{{ captured_at }}` | RFC-3339 | runtime | |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

A single JSON object conforming to `ConversationSummary` (`conversation_summary.v1`):

```
{
  "schema_version": "conversation_summary.v1",
  "conversation_id": "{{ conversation_id }}",
  "trip_intent_id": "{{ trip_intent_id }}",
  "customer_id": "{{ customer_id }}",
  "recap_text": "...",
  "recap_language": "{{ recap_language }}",
  "urgency": "<low|medium|high|critical>",
  "sentiment": "<positive|neutral|negative|frustrated>",
  "handoff_reason": "<HandoffReason | null>",
  "missing_fields": [
    { "path": "TripIntent.<path>", "reason": "<short>", "last_asked_turn_id": "<turn_id|null>" }
  ],
  "low_confidence_fields": ["TripIntent.<path>", ...],
  "rolling_summary_version": <integer | null>,
  "created_at": "{{ captured_at }}"
}
```

No `created_by_model` field — model identity is owned by TA-003 and is set by the runtime, NOT by this prompt (see hard boundary: no model names).

## Prompt Template

```
Produce the terminal conversation summary as structured JSON.

Conversation: {{ conversation_id }}
Trip intent: {{ trip_intent_id }}
Customer: {{ customer_id }}
Captured at: {{ captured_at }}
Recap language: {{ recap_language }}
Handoff reason (if any): {{ handoff_reason }}

TripIntent snapshot:
{{ trip_intent_snapshot }}

Rolling summary (if any):
{{ rolling_summary_text }}

# Schema

Conform exactly to `conversation_summary.v1` (id literal `"conversation_summary.v1"`). Field paths:
- `schema_version` — const "conversation_summary.v1".
- `conversation_id`, `trip_intent_id`, `customer_id` — pass through from inputs (customer_id is null if absent).
- `recap_text` — human-readable summary in `{{ recap_language }}`. 3–6 short sentences. Cover: destination + dates, party + origin, budget + currency, key preferences, key constraints, urgency / sentiment if non-default, next step (offer, handoff, callback). NO PII. NO model identity. NO marketing.
- `recap_language` — pass through.
- `urgency` — derive from `trip_intent_snapshot.urgency.value` if present, default `low`.
- `sentiment` — derive from `trip_intent_snapshot.sentiment.value` if present, default `neutral`.
- `handoff_reason` — set to `{{ handoff_reason }}` if non-null; else omit. Must be a value of `HandoffReason` enum: `ready_for_human`, `user_requested`, `low_confidence`, `frustration`, `policy`, `provider_failure`, `other`.
- `missing_fields` — for every required field still unfilled or low-confidence-and-uncritical:
  - `path` — TripIntent path (e.g. `TripIntent.budget.currency`).
  - `reason` — short ("not stated", "low confidence", "validation error unresolved").
  - `last_asked_turn_id` — if the clarify node asked about it, the turn id.
- `low_confidence_fields` — list of TripIntent paths where `ExtractedFact.confidence < 0.6` at conversation end.
- `rolling_summary_version` — pass through (integer) if `{{ rolling_summary_version }}` is non-null; else omit.
- `created_at` — `{{ captured_at }}`.

# recap_text writing rules

- 3–6 short sentences in `{{ recap_language }}`.
- Use ISO dates for the human readers downstream (human agents). Format: "Aug 10–18, 2026" or "10–18 Aug 2026" depending on locale (see `multilingual.md`). The structured `dates.earliest` / `dates.latest` on `trip_intent.v1` are the source of truth — recap is for humans.
- Include currency code (ISO-4217). Do NOT silently convert.
- Mention urgency if `high` or `critical`. Mention sentiment if `frustrated`.
- If `handoff_reason` is non-null, include a short closing clause: "Routed to a human agent (<reason in plain language>)."
- No PII beyond what is already on `CustomerProfile` and was used in conversation. The recap is human-agent-facing — names are okay if stored on profile, full passport numbers are NOT.
- No marketing copy. No model identity.

# Token-budget posture

- `NORMAL`: full recap (4–6 sentences), full `missing_fields` and `low_confidence_fields` enumerations.
- `WARNED`: 3–4 sentence recap. Full enumerations.
- `FALLBACK`: 3 sentence recap. Skip the optional `low_confidence_fields` enumeration if all CRITICAL fields are confirmed (route.destination, route.origin, dates, travelers, budget). Always keep `missing_fields` enumeration.
- `CUTOFF`: 2–3 sentence recap. Full `missing_fields` and `low_confidence_fields` (downstream human needs them to pick up the conversation). Set `handoff_reason = "policy"` if not already set by a handoff route.

# Output

Emit ONLY the JSON object described in the Output Contract. No prose, no commentary, no Markdown fences.
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| `trip_intent_snapshot` is largely empty (conversation abandoned early) | Set `urgency = "low"`, `sentiment = "neutral"`, `recap_text` describes what little was captured + "conversation ended early", `missing_fields` lists all required fields. |
| Multiple critical fields low-confidence | Include them all in `low_confidence_fields` even under FALLBACK. |
| Traveler explicitly asked NOT to be contacted | Include in `recap_text`: "Traveler asked not to be contacted." Do NOT route to handoff in this run. |
| `handoff_reason = "provider_failure"` | Mention in `recap_text` that catalog availability failed and the request was saved. See `GC-005`. |
| `handoff_reason = "frustration"` AND `urgency = "critical"` | Lead recap with urgency + sentiment cues so the human agent picks up context fast. See `GC-006`. |

## Golden conversation coverage

- `GC-001` t-005 → recap with `route.destination.iata = HKT`, `route.origin.iata = DXB`, `budget.amount_max = 8000`, `budget.currency = AED`, `status_proposed = ready_for_summary` (status set by runtime).
- `GC-002` t-005 → recap with `budget.amount_max = 5000`, `budget.currency = USD`, `route.destination.iata = SIN`. `low_confidence_fields` includes `TripIntent.preferences`.
- `GC-003` t-004 → recap with `route.destination.iata = IST`, `preferences.hotel_class = upscale`, `budget.amount_max = 6000`.
- `GC-004` t-003 → no trip planned; recap describes RAG-only conversation. `missing_fields` is broad. `urgency = low`, `sentiment = neutral`.
- `GC-005` t-003 → recap with provider-unavailable note, `handoff_reason = "provider_failure"` (or null if traveler accepted callback), quote_request was created.
- `GC-006` t-003 → recap with `urgency = "critical"`, `sentiment = "frustrated"`, `handoff_reason = "frustration"`, route DXB→LHR.
