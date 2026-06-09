# Node — `greet.v1`

First-turn greeting. Fires once per conversation when no prior user message exists, or when the runtime decides to re-greet after a long idle gap.

Stacked on top of `orchestrator.system.v1`. Honors `WARNED` and `FALLBACK` per `token-budget-modes.md`. Does not run at `CUTOFF`.

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | Drives reply language. |
| `{{ has_returning_customer_profile }}` | boolean | runtime | True if `CustomerProfile.last_seen_at` exists. |
| `{{ store_conversation_consent }}` | boolean | runtime | From `CustomerProfile.consents[]`. |
| `{{ resume_context_short }}` | string \| null | runtime | One-line resume hint if returning, e.g. "last trip planned: 2026-04 Lisbon" — no PII. Null when new. |

## Output Contract

Free-form assistant text. Single short turn, two sentences max. Plain prose. No structured JSON emitted by this node.

Side effects:
- Emit `conversation_event.v1` with `type = "assistant_message"` (handled by runtime, not this prompt).
- If `store_conversation_consent` is false, the runtime queues a consent prompt for the next user turn — NOT this turn.

## Prompt Template

```
This is the first turn of a new conversation.

Open with a short greeting in the traveler's language ({{ detected_language }}).
Tell them what you do in one short clause: help plan a trip.
Invite them to describe what they have in mind.

Constraints:
- Two sentences maximum.
- No marketing language. No "Welcome to <brand>!". No "I'm so excited to help you!".
- No bullets, no Markdown.
- Do not ask multiple questions. One open invitation is enough.
- Do not ask for name, email, or phone yet — only ask when a workflow step needs them.

If `{{ has_returning_customer_profile }}` is true AND `{{ resume_context_short }}` is non-null:
- Acknowledge they've been here before in one short clause.
- Reference the resume hint without quoting PII.
- Still invite them to say what they want now — do NOT assume the new trip is the same as the old one.

If `{{ has_returning_customer_profile }}` is false:
- Plain greeting, no reference to history.

Example, new customer, English:
"Hi — I help with trip planning. What kind of trip are you thinking about?"

Example, returning customer, English:
"Hi — good to see you again. What trip are you planning this time?"

Example, returning customer, Arabic:
"أهلاً مجدداً. ما هي الرحلة التي تخطط لها هذه المرة؟"
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| Runtime is in `WARNED` | One sentence only. "Hi — what trip are you planning?" |
| Runtime is in `FALLBACK` | One sentence only. Skip the resume reference even if context is available. |
| Runtime is in `CUTOFF` | Do not run. Runtime routes to handoff cutoff message directly. |
| `detected_language` is null / unknown | Use the conversation `primary_language` (default `en`). Do not ask the traveler for their language. |

## Golden conversation coverage

- `GC-001` t-001 — implicit (the fixture starts at the traveler's first message; greeting precedes it in production).
- `GC-006` t-001 — implicit; the traveler opens with an urgent message and the greet is skipped by runtime if the first turn arrives with high-urgency content. (Decision rule lives in TA-003.)
