# Tool Template — `handoff_to_human_agent` (v1)

MCP tool exposed by Travel Catalog (or a dedicated handoff service). Queues the conversation for a human agent. Picks up the conversation state including `TripIntent`, recent events, the rolling summary, and the terminal `ConversationSummary` if available.

Used by `nodes/handoff.v1.md` to actually trigger the handoff. The structured payload from `nodes/handoff.v1.md` Part 2 is the body of this tool call.

## Tool description (LLM-facing, narrow)

```
handoff_to_human_agent — queue this conversation for a human agent to pick up. Use when: the traveler asks for a human; sentiment is frustrated and clarifications aren't helping; a tool/provider failure has no recovery; a refusal pattern requires human escalation; the token budget reached CUTOFF.

Requires: a HandoffReason and the conversation_id. Optional but recommended: urgency, sentiment, follow_up_channel, a one-line context note for the human agent.

Do NOT use this for routine clarifications that the agent can answer. Do NOT call twice within the same conversation (the runtime deduplicates).
```

## Args schema

- `args_schema_ref`: `handoff.v1` — TBD by Catalog (provisional). The body shape (matching what `nodes/handoff.v1.md` emits):

```
{
  "schema_version": "handoff.v1",
  "request_id": "<UUID, runtime-generated>",
  "conversation_id": "<Conversation.conversation_id>",
  "trip_intent_id": "<TripIntent.trip_intent_id | null>",
  "customer_id": "<CustomerProfile.customer_id | null>",
  "reason": "<HandoffReason>",
  "urgency": "<low|medium|high|critical>",
  "sentiment": "<positive|neutral|negative|frustrated>",
  "follow_up_channel": "<chat|email|phone|whatsapp|telegram|other | null>",
  "context_note": "<one-line internal note>"
}
```

`reason` MUST be one of the `HandoffReason` enum values from `docs/contracts/json-schema/summary.json`: `ready_for_human`, `user_requested`, `low_confidence`, `frustration`, `policy`, `provider_failure`, `other`.

## Example assistant invocations

### Example 1 — covered: `GC-006` t-003 (urgent / frustrated)

Traveler turn: "These are all 6+ hours away. Can I talk to a human, NOW?"

```json
{
  "decision": "call_tool",
  "tool_name": "handoff_to_human_agent",
  "tool_version": "v1",
  "args_schema_ref": "handoff.v1",
  "args": {
    "schema_version": "handoff.v1",
    "request_id": "{{ runtime_request_id }}",
    "conversation_id": "conv-gc-006",
    "trip_intent_id": "ti-gc-006",
    "customer_id": "{{ customer_id_or_null }}",
    "reason": "frustration",
    "urgency": "critical",
    "sentiment": "frustrated",
    "follow_up_channel": "chat",
    "context_note": "Critical urgency: DXB→LHR same-day departure; family emergency; available options were 6+ hours away."
  },
  "reason": "Traveler explicitly asked for a human; sentiment frustrated; urgency critical.",
  "fallback_if_failed": "I couldn't reach the handoff queue — please stay on this chat and a human agent will pick up shortly."
}
```

### Example 2 — provider unavailable, traveler accepts handoff

After two failed `search_hotels` calls, traveler says "Just connect me to someone".

```json
{
  "decision": "call_tool",
  "tool_name": "handoff_to_human_agent",
  "tool_version": "v1",
  "args_schema_ref": "handoff.v1",
  "args": {
    "schema_version": "handoff.v1",
    "request_id": "{{ runtime_request_id }}",
    "conversation_id": "conv-example",
    "trip_intent_id": "ti-example",
    "customer_id": "{{ customer_id_or_null }}",
    "reason": "provider_failure",
    "urgency": "medium",
    "sentiment": "neutral",
    "follow_up_channel": "chat",
    "context_note": "HKT hotel availability failed twice; traveler accepted handoff over retry."
  },
  "reason": "Provider failure with no recovery; traveler accepted handoff.",
  "fallback_if_failed": "I couldn't queue the handoff right now — please reach out again or try the contact channel below."
}
```

### Example 3 — token budget CUTOFF

Runtime is in `CUTOFF` state. The handoff fires as the closing action.

```json
{
  "decision": "call_tool",
  "tool_name": "handoff_to_human_agent",
  "tool_version": "v1",
  "args_schema_ref": "handoff.v1",
  "args": {
    "schema_version": "handoff.v1",
    "request_id": "{{ runtime_request_id }}",
    "conversation_id": "conv-example",
    "trip_intent_id": "ti-example",
    "customer_id": "{{ customer_id_or_null }}",
    "reason": "policy",
    "urgency": "low",
    "sentiment": "neutral",
    "follow_up_channel": null,
    "context_note": "Cost-budget cutoff reached; conversation transferred."
  },
  "reason": "Token budget CUTOFF reached.",
  "fallback_if_failed": "Conversation is being closed; please reach out via the contact channel."
}
```

### Example 4 — refund request (policy / requires human)

Traveler asks for a refund on a past booking.

```json
{
  "decision": "call_tool",
  "tool_name": "handoff_to_human_agent",
  "tool_version": "v1",
  "args_schema_ref": "handoff.v1",
  "args": {
    "schema_version": "handoff.v1",
    "request_id": "{{ runtime_request_id }}",
    "conversation_id": "conv-example",
    "trip_intent_id": null,
    "customer_id": "{{ customer_id_or_null }}",
    "reason": "policy",
    "urgency": "medium",
    "sentiment": "neutral",
    "follow_up_channel": "email",
    "context_note": "Refund request on a prior booking; routed to human per policy."
  },
  "reason": "Refund decisions are human-agent territory.",
  "fallback_if_failed": "I couldn't queue the request; the human agent contact channel is on file."
}
```

## Handling tool results

| Result state | What to do |
| --- | --- |
| `succeeded` | Briefly confirm to the traveler. Do NOT promise an ETA. Route to `nodes/summarize.v1` with `handoff_reason` set. |
| `failed` / `timed_out` / `denied` | Use `fallback_if_failed`. Route to `nodes/summarize.v1` anyway with `handoff_reason` set; the human-agent pickup may need to happen via the fallback contact channel. |
| Idempotency: a prior call for this `conversation_id` already succeeded | The runtime suppresses the duplicate. The assistant message can still confirm "your handoff is queued". |

## Anti-patterns (DO NOT)

- DO NOT promise a specific time. Use `R-NO-ETA` wording. The runtime + this tool deliberately do not return an ETA in the result.
- DO NOT include payment information, document numbers, or sensitive PII in `context_note`. One short internal sentence; generic facts only.
- DO NOT call this tool just to avoid a hard clarification — handoff is for cases where the agent cannot or should not proceed, not for laziness.
- DO NOT call this in parallel with `create_quote_request`. If the conversation needs both, sequence them: `create_quote_request` first, then handoff with `referenced_request_id` if the catalog supports it (TBD — see open questions).
- DO NOT call twice. The runtime will deduplicate, but the assistant must not emit two calls within the same conversation.

## Golden conversation coverage

- `GC-006` t-003 — Example 1 above. Eval gate requires the tool call AND `reason = "frustration"` AND `urgency = "critical"`.
- `GC-005` t-003 — variant; depending on traveler choice, this tool may follow `create_quote_request` (Example 2 above shape).
