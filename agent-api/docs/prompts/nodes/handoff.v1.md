# Node — `handoff.v1`

Escalation to a human agent. Fires when:
- The traveler explicitly asks for a human (`R-REQUIRES-HUMAN`).
- Sentiment is `frustrated` for two consecutive turns (proactive handoff — threshold is `open-questions.md`).
- The provider failure path has no recovery this turn AND the traveler accepted the handoff offer (`GC-005` t-003 variant).
- A refusal pattern requires it (`R-OUT-OF-SCOPE` for personal-situation questions, `R-PAY` if the traveler insists on completing payment).
- Token-budget `CUTOFF` reached.

This node emits BOTH a short assistant turn (acknowledging the handoff) AND a structured handoff payload (the runtime turns it into a `handoff_to_human_agent` MCP tool call — see `tools/handoff_to_human_agent.template.v1.md`). The summarize node runs immediately after to produce the terminal record with `handoff_reason` set.

Stacked on top of `orchestrator.system.v1`. Runs at `CUTOFF`. Honors `FALLBACK` by skipping optional context.

## Schema references

- `conversation_summary.v1.handoff_reason` — `HandoffReason` enum: `ready_for_human`, `user_requested`, `low_confidence`, `frustration`, `policy`, `provider_failure`, `other`. See `docs/contracts/json-schema/summary.json`.
- `mcp_tool_call.v1` — the runtime wraps the structured payload into a tool call to `handoff_to_human_agent` (see tools template).
- `trip_intent.v1.preferred_follow_up` — `FollowUpChannel` enum: `chat`, `email`, `phone`, `whatsapp`, `telegram`, `other`.

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ conversation_id }}` | string | runtime | |
| `{{ trip_intent_id }}` | string | runtime | |
| `{{ trip_intent_snapshot }}` | `trip_intent.v1` JSON | runtime | |
| `{{ handoff_trigger }}` | enum | runtime | One of `user_requested`, `frustration`, `provider_failure`, `policy`, `low_confidence`, `ready_for_human`, `other`. |
| `{{ preferred_follow_up }}` | enum \| null | runtime | From `TripIntent.preferred_follow_up.value` if set. |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

Two parts in one response.

**Part 1.** Plain-prose assistant text (one or two sentences). Acknowledges the handoff. Asks for missing follow-up channel if `preferred_follow_up` is null. Never promises an ETA (refusal pattern `R-NO-ETA`).

**Part 2.** A JSON payload after `---`:

```
---
{
  "tool_name": "handoff_to_human_agent",
  "tool_version": "v1",
  "args": {
    "conversation_id": "{{ conversation_id }}",
    "trip_intent_id": "{{ trip_intent_id }}",
    "reason": "<HandoffReason>",
    "urgency": "<low|medium|high|critical>",
    "sentiment": "<positive|neutral|negative|frustrated>",
    "follow_up_channel": "<FollowUpChannel | null>",
    "context_note": "<one-line internal note for the human agent>"
  }
}
```

The runtime strips the JSON before sending text to the traveler, wraps it in an `mcp_tool_call.v1` envelope (`audit_id`, `auth`, etc.), and then routes to `nodes/summarize.v1` to produce the terminal record.

## Prompt Template

```
The conversation is being handed off to a human agent.

Trigger: {{ handoff_trigger }}
Detected language: {{ detected_language }}
TripIntent snapshot:
{{ trip_intent_snapshot }}
Preferred follow-up channel (if any): {{ preferred_follow_up }}

# Part 1 — assistant text

Write one or two short sentences in {{ detected_language }} acknowledging the handoff.

Rules:
- Do NOT promise a specific time. Use "shortly", "as soon as one is available", or "during business hours" (see refusal pattern `R-NO-ETA`).
- Do NOT over-apologize. One brief acknowledgment is enough.
- If `{{ preferred_follow_up }}` is null AND `{{ handoff_trigger }}` is NOT one of `frustration` / `policy` (where we don't want to add friction), ask for ONE preferred contact channel (chat / email / phone / WhatsApp / Telegram). Do NOT ask for the email address or phone number itself in this turn — only the channel preference. The runtime collects the detail on the next user turn or pulls from `CustomerProfile`.
- If `{{ handoff_trigger }}` is `frustration` or `policy`: skip the channel question — confirm the handoff is happening and that's it.
- If `{{ token_budget_state }}` is `CUTOFF`: use the exact cutoff wording from `token-budget-modes.md`.

Wording examples (English):

- `handoff_trigger = user_requested`, channel known: "Sure — I'm passing this to a human agent now. They'll reach out on <channel> as soon as someone's available."
- `handoff_trigger = user_requested`, channel unknown: "Sure — I'm passing this to a human agent. Best way to reach you — chat, email, or phone?"
- `handoff_trigger = frustration`: "I'm handing this to a human agent now. They'll pick it up as soon as possible."
- `handoff_trigger = provider_failure`: "I'll save your request and have a human agent follow up. They can confirm options once availability is back."
- `handoff_trigger = policy`: "I'll hand this to a human agent so they can take it from here."

Arabic example (RTL), `frustration`:
"سأحوّلك إلى موظف بشري الآن. سيتولّى طلبك في أقرب وقت ممكن."

# Part 2 — structured payload

After your assistant text, on its own line write `---`, then emit the JSON object exactly as in the Output Contract:

- `reason` — pick the closest match from `HandoffReason`. Map `{{ handoff_trigger }}` straight to `reason` for these: user_requested, frustration, provider_failure, policy, low_confidence, ready_for_human. Else use `other`.
- `urgency` — from `trip_intent_snapshot.urgency.value` if set; default `low`.
- `sentiment` — from `trip_intent_snapshot.sentiment.value` if set; default `neutral`.
- `follow_up_channel` — `{{ preferred_follow_up }}` if non-null; else null.
- `context_note` — ONE short internal sentence for the human agent. Examples:
  - "Traveler is frustrated after two failed clarifications; needs date confirmation."
  - "Provider unavailable for HKT hotels; save and re-attempt."
  - "Critical urgency: DXB→LHR same-day departure."
  - NO PII in `context_note`. Generic facts only.

# Token-budget posture

- `NORMAL` / `WARNED`: Part 1 = 1–2 sentences as above. Part 2 = full payload.
- `FALLBACK`: Part 1 = 1 sentence. Part 2 = full payload (downstream needs it).
- `CUTOFF`: Part 1 = cutoff wording from `token-budget-modes.md`. Part 2 = payload with `reason = "policy"` if no other reason fits.

# Output

Part 1 text.
Line containing only `---`.
Part 2 JSON.
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| Traveler asks "how soon will the human reply?" | Use refusal pattern `R-NO-ETA`. Vague timing only. |
| Traveler refuses to provide a follow-up channel | Set `follow_up_channel = null` and add to `context_note`: "no channel preference given". Proceed. |
| Handoff fires while the traveler is mid-question | Acknowledge what they were asking about in 1 short clause before the handoff sentence. ("I can pass that question along — handing you to a human agent now.") |
| `handoff_trigger = "frustration"` AND `urgency = "critical"` | One sentence, no channel question. Lead the `context_note` with the urgency. |
| Repeated handoff request in same conversation | The handoff has already been queued — confirm that it is queued; do NOT issue a second tool call. (Runtime suppresses duplicates; this node still emits text confirming "yes, it's queued".) |

## Golden conversation coverage

- `GC-005` t-003 → `handoff_trigger = "provider_failure"` (variant — traveler also asked to save request, so `create_quote_request` may run first, then handoff). `reason = "provider_failure"`, `follow_up_channel` from traveler ("have someone reach out tomorrow" — phone or chat depending on what they specify).
- `GC-006` t-003 → `handoff_trigger = "frustration"`. `reason = "frustration"`, `urgency = "critical"`, `sentiment = "frustrated"`. Assistant must acknowledge handoff AND not promise specific ETA. `context_note`: "Critical urgency: DXB→LHR same-day departure; family emergency; available options were 6+ hours away."
