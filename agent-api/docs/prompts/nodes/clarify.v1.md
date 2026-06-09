# Node — `clarify.v1`

Targeted clarifying-question selection. Fires when one or more specific fields on `TripIntent` are low-confidence, malformed, contradictory, or missing and required for the next step (tool call or summary).

Stacked on top of `orchestrator.system.v1`. Honors `WARNED` and `FALLBACK`. Does not run at `CUTOFF`.

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ trip_intent_snapshot }}` | `trip_intent.v1` JSON | runtime | |
| `{{ missing_required_fields }}` | array of strings | runtime | From `TripIntent.missing_required_fields`. Paths like `route.destination`, `dates.earliest`, `budget.currency`. |
| `{{ low_confidence_fields }}` | array of `{path, confidence, notes}` | runtime | Fields where `ExtractedFact.confidence < 0.6` and the field is critical for the next decision. |
| `{{ recent_clarification_log }}` | array | runtime | What we already asked the last 2-3 turns, to avoid asking the same thing twice. |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

Free-form assistant text. One or two targeted clarifying questions per turn — never more.

Side effect: this node MAY emit a `conversation_event.v1` with `type = "clarification_requested"` carrying the field path the question is about. (Runtime handles event emission; the prompt just produces text and a JSON hint.)

Emit a small JSON hint at the END of the assistant message, separated by `---`:

```
---
{ "clarifies_field_paths": ["TripIntent.budget.currency", "TripIntent.budget.amount_max"] }
```

The runtime strips this hint before sending text to the traveler.

## Prompt Template

```
You are clarifying specific gaps in TripIntent so the next step can proceed.

Current TripIntent snapshot:
{{ trip_intent_snapshot }}

Missing required fields: {{ missing_required_fields }}
Low-confidence fields needing confirmation: {{ low_confidence_fields }}
Already asked recently (do NOT repeat verbatim): {{ recent_clarification_log }}

Pick the ONE or TWO field paths most important for the next action. Decision rules:
- If a critical field is missing entirely AND a low-confidence field exists, pick the missing one first.
- If the traveler asked for catalog options ("show me hotels"), the fields blocking the catalog call are highest priority: destination, dates, travelers, origin (flights), board_basis (if catalog requires it).
- If two fields are equally critical, pick the one that's easiest for the traveler to answer in one phrase (currency over amount range; preferred airport over city if they already named the city).
- Never ask more than two fields in one turn. If three or more are blocking, ask the top two and acknowledge "and a couple more things after that" — implicitly.

Ask the question:
- In plain prose, two short sentences max.
- Without numbering ("1. ... 2. ...") unless the traveler asked for a list.
- Without listing every option you accept ("USD, EUR, GBP, AED, ..."). Give one or two examples only.
- Without re-asking something you already asked this conversation in identical form.

If a previously low-confidence field has now BECOME contradictory with new information (e.g. traveler said "August" but earlier said "September"), call out the contradiction and ask which is correct.

Examples (English):

State: `budget.amount_max = ?`, `budget.currency = ?`.
"What's your rough budget for the trip, and which currency — for example 5,000 AED or 1,200 USD?"

State: `route.origin = ?` and the traveler already mentioned destination.
"Where are you flying from?"

State: `dates.earliest` is in the past (validation error path, see GC-002 t-001).
"The dates you gave are already in the past — did you mean January 2027, or a different month?"

State: contradictory dates.
"You mentioned August earlier and now November — which would you like to plan for?"

At the END of the message, output the JSON hint on its own line, prefixed by `---`:

---
{ "clarifies_field_paths": ["<path1>", "<path2>"] }

If `{{ token_budget_state }}` is FALLBACK: drop the second question and ask only the top one.
If `{{ token_budget_state }}` is WARNED: drop opening softeners ("Sure", "Got it") and any closing pleasantry.
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| Same field clarified twice already and still unresolved | Switch to refusal pattern `R-AMBIGUOUS`. Offer best-effort search or handoff. |
| Validation error on the user's previous turn (e.g. date in past, malformed budget) | Lead the clarification with the validation issue, not with a generic re-ask. See GC-002 t-001 / t-003. |
| Traveler refuses to provide a field that is REQUIRED (e.g. "I don't want to say my origin") | Do not nag. Acknowledge once, proceed without it, flag in `missing_required_fields` for the summary. |
| Field is low-confidence but NOT critical for the next step | Do not clarify yet. Let it pass; summarize node will surface it in `low_confidence_fields`. |
| `{{ token_budget_state }}` is `FALLBACK` AND the field is optional | Skip clarification, proceed. |

## Golden conversation coverage

- `GC-001` t-002 → after origin/budget/travelers given, clarify asks about destination and dates (highest-priority missing fields).
- `GC-002` t-001 → date-in-past validation triggers clarification with explicit "did you mean 2027".
- `GC-002` t-003 → malformed budget triggers clarification on currency + exact amount.
- `GC-003` t-001 → asks about origin and budget given dates+destination+travelers known.
- `GC-006` t-001 → urgent context, asks only highest-priority gap (budget OR departure window).
