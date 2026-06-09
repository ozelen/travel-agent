# Node — `call_catalog_tool.v1`

Tool-call decision prompt. Fires when extraction + clarify have filled enough of `TripIntent` that the traveler can be shown options, OR when the traveler explicitly asks for options ("show me hotels", "what flights are there", "any availability?").

This node decides WHICH MCP tool to call and emits the structured tool-call args. The actual tool invocation, retry, and result-event emission belong to the runtime. Argument shapes and per-tool guidance live in `tools/*.template.v1.md`.

Stacked on top of `orchestrator.system.v1`. Honors `FALLBACK` (cap retries, prefer cached). Does not run at `CUTOFF`.

## Schema references

- `mcp_tool_call.v1` — `docs/contracts/json-schema/mcp_tool_call.json` (id `mcp_tool_call.v1`). The runtime fills `audit_id`, `tool_call_id`, `auth`, `started_at`, etc. This node emits the LLM-side intent that the runtime wraps.
- `catalog_search.v1` — `docs/contracts/json-schema/catalog.json` (`CatalogSearchRequest` def) — shape of `search_hotels` and `search_flights` args.
- `conversation_event.v1` — `tool_call_started`, `tool_call_completed` events.

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ user_message_text }}` | string | runtime | |
| `{{ trip_intent_snapshot }}` | `trip_intent.v1` JSON | runtime | |
| `{{ catalog_tool_inventory }}` | array | runtime | List of available MCP tools with descriptions (the runtime composes from `tools/*.template.v1.md`). |
| `{{ recent_tool_calls }}` | array of `mcp_tool_call.v1` | runtime | This turn's prior calls (for retry-cap enforcement). |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

A JSON object describing the tool call decision, or a JSON object saying "no tool, defer to clarify".

```
{
  "decision": "call_tool" | "no_tool",
  "tool_name": "search_hotels" | "search_flights" | "get_destination_details" | "check_price_freshness" | "create_quote_request" | "handoff_to_human_agent" | "retrieve_policy_context",
  "tool_version": "v1",
  "args_schema_ref": "<schema id from contract>",
  "args": { ... },           # tool-specific, per `tools/<name>.template.v1.md`
  "reason": "<one-line reason>",
  "fallback_if_failed": "<text the assistant should say if the tool fails>"
}
```

If `decision = "no_tool"`, omit `tool_name`, `args`, etc. and set `reason` to why (typically "missing required field <path>" or "would duplicate recent_tool_calls").

The runtime wraps the emitted args inside a full `mcp_tool_call.v1` record (`tool_call_id`, `conversation_id`, `turn_id`, `audit_id`, `auth`, `started_at`).

## Prompt Template

```
The traveler has asked for options or extraction has filled enough of TripIntent to propose. Decide whether to call a catalog tool, and if so which one with what arguments.

User message:
{{ user_message_text }}

TripIntent snapshot:
{{ trip_intent_snapshot }}

Available tools:
{{ catalog_tool_inventory }}

Recent tool calls this turn:
{{ recent_tool_calls }}

# Decision rules

1. Map the user request to a tool:
   - Hotels ("hotels", "stays", "where can I sleep") → `search_hotels`.
   - Flights ("flights", "how do I get there") → `search_flights`.
   - Both at once ("hotels and flights", "options for the trip") → emit ONE call this turn (highest-priority based on what's most blocking), and let the runtime sequence the next on the following turn. If `{{ token_budget_state }}` is `NORMAL` or `WARNED`, you MAY emit two tool calls — the runtime will issue them in parallel. Under `FALLBACK`, always pick one.
   - Destination facts that catalog can answer ("what's the weather in October", "is this region family-friendly") → `get_destination_details`.
   - Price freshness re-check on a previously shown offer → `check_price_freshness`.
   - Traveler asks to save the request / have someone reach out → `create_quote_request`.
   - Traveler asks for a human OR refusal pattern requires handoff → `handoff_to_human_agent`.
   - Policy / refund / cancellation / general policy question → `retrieve_policy_context` (see `nodes/retrieve_policy_context.v1.md` for the answer step; this node just decides to call).

2. Required-field gate:
   - `search_hotels` requires: destination IATA or city, check_in (date), check_out (date), travelers (count).
   - `search_flights` requires: origin IATA or city, destination IATA or city, dates (at least `earliest`), travelers (count).
   - If a required field is missing or low-confidence (< 0.6), decide `no_tool` and let the runtime route to `nodes/clarify.v1`. Set `reason = "missing required field <path>"`.

3. Retry cap (FALLBACK + NORMAL):
   - If `recent_tool_calls` already contains a call to the same `tool_name` with the same args this turn AND the prior status was `failed` / `timed_out`, do NOT retry within the same turn. Decide `no_tool` with `reason = "recent failure, no immediate retry"`.
   - Under `FALLBACK`, cap is 0 retries per turn. Under `NORMAL`, cap is 1 retry per turn per tool. See `cost-controls.md`.

4. PII / consent gate:
   - `create_quote_request` requires `share_with_human_agent` consent on `CustomerProfile.consents[]` AND a follow-up channel. If consent is missing, decide `no_tool` with `reason = "missing consent: share_with_human_agent"`. If channel is missing, decide `no_tool` with `reason = "missing follow_up_channel"`.

5. Build the args:
   - Pull values from `trip_intent_snapshot`. NEVER invent values not present in state.
   - Use schema-canonical normalized values: IATA codes, ISO dates, ISO-4217 currency, enum-canonical board_basis, etc.
   - DO NOT include free-form user paraphrase in args (e.g. do not send `destination: "Phuket, Thailand, somewhere warm"`; send `destination: {"iata": "HKT", "name": "Phuket"}`).
   - Use the tool template `tools/<tool_name>.template.v1.md` for examples of the args shape.

6. fallback_if_failed:
   - Always write a one-sentence assistant fallback for the runtime to play if the tool call fails (see refusal `R-PROVIDER-FAILED`). Example: "I can't get live hotel availability for Phuket right now — I can save your request or try again in a moment."

# Output

Emit ONLY the JSON object described in the Output Contract. No prose, no commentary, no Markdown fences.
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| Required field missing | `decision = "no_tool"`, route to clarify. |
| Recent same-args call failed this turn | `decision = "no_tool"`, `reason = "recent failure"`. Runtime routes to refusal pattern `R-PROVIDER-FAILED` if no recovery. |
| Tool result returns 0 offers | NOT this node — handled in `propose_offers.v1` and the tool template. |
| Traveler asks for handoff while a tool is in flight | Cancel the in-flight intent, decide `handoff_to_human_agent` with `reason` from the orchestrator (frustration / user_requested). |
| Traveler tries to pay through chat | `decision = "no_tool"`, runtime routes to refusal `R-PAY`. |
| `{{ token_budget_state }}` is `FALLBACK` and user asked for both hotels and flights | Pick ONE — prefer the user's first noun. |

## Golden conversation coverage

- `GC-001` t-004 → `search_hotels` with destination.iata HKT, check_in 2026-08-10, check_out 2026-08-18, travelers 4, board_basis half_board.
- `GC-003` t-003 → both `search_hotels` AND `search_flights` (under NORMAL; user explicitly asked side-by-side).
- `GC-004` t-001, t-002 → `retrieve_policy_context` (decision lives here; answer in `nodes/retrieve_policy_context.v1.md`).
- `GC-005` t-001 → `search_hotels`; runtime later returns `failed`/`upstream-unavailable`; this node's `fallback_if_failed` text is what the assistant says.
- `GC-005` t-002 → traveler asks to retry; one retry allowed under NORMAL; `recent_tool_calls` already shows failure → may attempt again.
- `GC-005` t-003 → `create_quote_request` with `trip_intent_id` + follow_up channel.
- `GC-006` t-002 → `search_flights` with direct_only=false (user said "just get me there").
- `GC-006` t-003 → `handoff_to_human_agent` with `reason = "frustration"`, `urgency = "critical"`.
