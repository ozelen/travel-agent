# Tool Template — `create_quote_request` (v1)

MCP tool exposed by Travel Catalog. Saves the current `TripIntent` + optionally a referenced offer as a quote request for a human agent to follow up on. This is the "save and have someone reach out" path — NOT a booking.

Used by `nodes/call_catalog_tool.v1.md`. Often the last meaningful tool call in conversations where the catalog is unavailable (`GC-005`) or the traveler wants offline follow-up.

## Tool description (LLM-facing, narrow)

```
create_quote_request — save the current trip request so a human agent can follow up. Use when the traveler asks to "save my request", "have someone call me", "send me a quote", or when the catalog is unavailable and we're offering offline follow-up. Requires: trip_intent_id, a preferred follow-up channel. Optional: a specific offer the traveler liked.

Do NOT use to book or confirm anything — this tool only creates a request record. Do NOT call if `share_with_human_agent` consent is missing.
```

## Args schema

- `args_schema_ref`: `catalog_quote_request.v1` — TBD by Catalog (provisional). The body shape:

```
{
  "schema_version": "catalog_quote_request.v1",
  "request_id": "<UUID, runtime-generated>",
  "trip_intent_id": "<TripIntent.trip_intent_id>",
  "conversation_id": "<Conversation.conversation_id>",
  "customer_id": "<CustomerProfile.customer_id | null>",
  "follow_up_channel": "<chat|email|phone|whatsapp|telegram|other>",
  "follow_up_channel_required": true,
  "follow_up_window_hint": "<short string, optional, e.g. 'tomorrow morning'>",
  "referenced_offer_id": "<offer_id, optional>",
  "internal_note": "<short text, optional>"
}
```

## Example assistant invocations

### Example 1 — covered: `GC-005` t-003

Traveler turn: "OK, just save my request and have someone reach out tomorrow."
TripIntent state: HKT destination, DXB origin, 4 travelers, 8000 AED budget. Provider was unavailable.

```json
{
  "decision": "call_tool",
  "tool_name": "create_quote_request",
  "tool_version": "v1",
  "args_schema_ref": "catalog_quote_request.v1",
  "args": {
    "schema_version": "catalog_quote_request.v1",
    "request_id": "{{ runtime_request_id }}",
    "trip_intent_id": "ti-gc-005",
    "conversation_id": "conv-gc-005",
    "customer_id": "{{ customer_id_or_null }}",
    "follow_up_channel": "chat",
    "follow_up_channel_required": true,
    "follow_up_window_hint": "tomorrow",
    "internal_note": "Provider availability failed for HKT hotels; traveler accepted offline follow-up."
  },
  "reason": "Traveler accepted offline follow-up after provider failure; save request for human agent.",
  "fallback_if_failed": "I couldn't save your request just now — let me hand you to a human agent directly."
}
```

### Example 2 — saving a request after a successful offer presentation

Traveler turn: "Send me a formal quote for the second hotel."
Most recent `propose_offers.v1` presented `offer_id = "off-ist-h2345"`.

```json
{
  "decision": "call_tool",
  "tool_name": "create_quote_request",
  "tool_version": "v1",
  "args_schema_ref": "catalog_quote_request.v1",
  "args": {
    "schema_version": "catalog_quote_request.v1",
    "request_id": "{{ runtime_request_id }}",
    "trip_intent_id": "ti-example",
    "conversation_id": "conv-example",
    "customer_id": "{{ customer_id_or_null }}",
    "follow_up_channel": "email",
    "follow_up_channel_required": true,
    "referenced_offer_id": "off-ist-h2345",
    "internal_note": "Traveler asked for a formal quote on the upscale all-inclusive option."
  },
  "reason": "Traveler asked for a formal quote on a specific presented offer.",
  "fallback_if_failed": "I couldn't save the quote request — I'll hand this to a human agent."
}
```

### Example 3 — short save, channel unknown, request channel choice first

If `follow_up_channel` is null AND `TripIntent.preferred_follow_up` is null, the assistant must ask the traveler which channel BEFORE calling this tool. So the actual decision in that turn is:

```json
{
  "decision": "no_tool",
  "reason": "missing follow_up_channel; ask traveler which channel to use (chat / email / phone)."
}
```

## Handling tool results

| Result state | What to do |
| --- | --- |
| `succeeded` | Confirm in plain prose. "Saved — a human agent will reach out on <channel>." Route to `nodes/summarize.v1`. |
| `failed` / `timed_out` | Use `fallback_if_failed`. Route to `nodes/handoff.v1` with `handoff_trigger = "provider_failure"` so the human agent still sees the request via the handoff path. |
| `denied` | Internal authorization failure (most likely consent missing). Route to refusal `R-MISSING-CONSENT`. |

## Anti-patterns (DO NOT)

- DO NOT call this without an explicit traveler signal that they want offline follow-up. Saving is an action; do not save speculatively.
- DO NOT include payment information, document numbers, or any PII beyond what is already on `CustomerProfile`. The internal_note is a SHORT internal note, not a transcript.
- DO NOT call this when `share_with_human_agent` consent is missing — fail open to a clarification ("can I pass this to a human agent?") before retrying.
- DO NOT promise a specific reach-out time. The `follow_up_window_hint` is a hint, not a commitment. Use refusal `R-NO-ETA` wording when the traveler asks "when".

## Golden conversation coverage

- `GC-005` t-003 — Example 1 above. Eval gate requires the tool call AND `follow_up_channel_required: true` in args.
