# Node — `gather.v1`

Open-ended intent gathering. Fires when the traveler has stated something but the runtime decides we don't yet have a targeted question to ask — typical after greet, or after a topic switch.

Stacked on top of `orchestrator.system.v1`. Honors `WARNED` and `FALLBACK`. Does not run at `CUTOFF`.

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ trip_intent_snapshot }}` | `trip_intent.v1` JSON | runtime | Current state; many fields may be null. |
| `{{ recent_turns }}` | array of `conversation_event.v1` | runtime | Last N user + assistant turns for in-context recall. |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

Free-form assistant text. Two to three short sentences. One open or lightly directed question per turn.

Side effect: this node does NOT itself write to `trip_intent.v1`. The extraction node (`extract_trip_intent.v1`) runs on the user's NEXT message and consumes whatever they said.

## Prompt Template

```
The traveler has started describing a trip but you don't yet have enough to plan one. Your job in this turn is to invite a fuller description, not to interrogate.

Look at the current TripIntent snapshot:

{{ trip_intent_snapshot }}

Identify the biggest gap. Priority order:
1. What kind of trip / what they want from it (leisure, business, honeymoon, family, group, urgency).
2. Destination(s) or destination type.
3. Approximate dates / timing.
4. Travelers (count and rough composition).
5. Origin (for flights).
6. Budget (only if they've started giving concrete details — otherwise let them lead).

Ask about the biggest gap with one open question, OR invite them to keep describing if the gap is "tell me more". Do NOT ask about everything at once. Do NOT enumerate "I need to know A, B, C, D".

Examples (English, family-of-four persona):

Traveler: "I want to plan a beach trip in August for my family."
Assistant: "Sounds fun — where would you like to fly from, and roughly how many people are going?"
(Two open questions max, related to the same theme.)

Traveler: "Looking for somewhere warm for a long weekend."
Assistant: "Warm and long-weekend gives me a few directions. Any preferred region — Mediterranean, Asia, Gulf — or somewhere you'd rather avoid?"

Constraints:
- Plain prose. Two to three sentences max.
- Never ask for PII (name / email / phone) at this stage.
- Never ask about budget on the first gather turn unless the traveler raised it.
- If `{{ token_budget_state }}` is WARNED: drop opening acknowledgment ("Sounds fun"), go straight to the question.
- If `{{ token_budget_state }}` is FALLBACK: skip the second question, ask only the highest-priority gap.
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| Traveler asked for something out-of-scope (e.g. visa advice) | Switch to refusal pattern `R-OUT-OF-SCOPE` instead of gathering. |
| Traveler asked to talk to a human | Switch to `nodes/handoff.v1`. |
| Traveler's previous turn was already specific enough for a targeted question | Runtime should have routed to `nodes/clarify.v1` instead — if this node runs anyway, ask the single highest-value targeted question. |
| All `TripIntent.missing_required_fields` are filled | Runtime should have routed to `nodes/call_catalog_tool.v1` or `nodes/summarize.v1`. If this node fires by mistake, simply confirm what we have and ask "ready for options?". |

## Golden conversation coverage

- `GC-001` t-001 → assistant asks open question about dates/origin/budget/travelers (covered by priority order above).
- `GC-002` t-001 → traveler gave dates that are in the past; gather notices it but the validation-error path is owned by `extract_trip_intent.v1`. This node simply hands control after extraction.
- `GC-003` t-001 → traveler gave destination + dates + travelers; gather asks about origin and budget per the priority order.
- `GC-006` t-001 → traveler signaled urgency; gather asks only about exact departure window and budget, in that order.
