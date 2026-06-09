# Tool Template — `check_price_freshness` (v1)

MCP tool exposed by Travel Catalog. Re-checks a previously presented offer's price and availability. The traveler may take a while to think about a quoted price; this tool confirms whether the cached / live price the assistant cited is still valid before the assistant proceeds with a quote request or summary.

Used by `nodes/call_catalog_tool.v1.md`. The result is read directly into assistant text or the summary.

## Tool description (LLM-facing, narrow)

```
check_price_freshness — re-verify that a previously shown offer's price and availability are still valid. Use when an offer was shown in an earlier turn and the traveler is about to commit to a quote request or summary. Requires: the offer_id from a previous search response.

Do NOT use to fetch new offers (use search_hotels / search_flights). Do NOT use to compare prices across providers (the catalog handles ranking).
```

## Args schema

- `args_schema_ref`: `catalog_price_freshness_query.v1` — TBD by Catalog (provisional, same caveat as `get_destination_details`). The minimum body shape:

```
{
  "schema_version": "catalog_price_freshness_query.v1",
  "request_id": "<UUID, runtime-generated>",
  "offer_id": "<offer_id from a prior CatalogOffer>",
  "max_age_seconds": <int, runtime/policy-configured>
}
```

## Example assistant invocations

### Example 1 — confirming a hotel offer before quote request

Traveler turn: "Yes, the second one. Save the request."
Most recent `propose_offers.v1` presented `offer_id = "off-hkt-h1234"`.

```json
{
  "decision": "call_tool",
  "tool_name": "check_price_freshness",
  "tool_version": "v1",
  "args_schema_ref": "catalog_price_freshness_query.v1",
  "args": {
    "schema_version": "catalog_price_freshness_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "offer_id": "off-hkt-h1234",
    "max_age_seconds": 300
  },
  "reason": "Traveler is about to commit to a quote request; verifying the cached price is still valid before saving.",
  "fallback_if_failed": "I can't confirm the price is still current — I'll flag it on the request so the human agent re-checks."
}
```

### Example 2 — confirming a flight offer after a long pause

Traveler turn after 10+ minutes: "Let's go with the second flight from this morning."

```json
{
  "decision": "call_tool",
  "tool_name": "check_price_freshness",
  "tool_version": "v1",
  "args_schema_ref": "catalog_price_freshness_query.v1",
  "args": {
    "schema_version": "catalog_price_freshness_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "offer_id": "off-ist-f5678",
    "max_age_seconds": 120
  },
  "reason": "Significant gap since the offer was shown; re-verify before locking it in.",
  "fallback_if_failed": "I can't re-check that flight price right now — the human agent will confirm on follow-up."
}
```

### Example 3 — bulk check before terminal summary

```json
{
  "decision": "call_tool",
  "tool_name": "check_price_freshness",
  "tool_version": "v1",
  "args_schema_ref": "catalog_price_freshness_query.v1",
  "args": {
    "schema_version": "catalog_price_freshness_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "offer_id": "off-bcn-h9876"
  },
  "reason": "About to summarize a session that referenced one specific hotel offer.",
  "fallback_if_failed": "I can't confirm the latest price — I'll note the timestamp on the recap so the agent can re-verify."
}
```

## Handling tool results

| Result state | What to do |
| --- | --- |
| `succeeded`, price unchanged | Proceed silently — no need to call attention to it. |
| `succeeded`, price changed within tolerance | Mention "the price has shifted slightly to <new amount>" before proceeding. |
| `succeeded`, price changed significantly (> threshold) | Surface the change clearly. Ask whether the traveler still wants to proceed with the new price. |
| `succeeded`, offer no longer available | Tell the traveler. Offer to re-run `search_hotels` / `search_flights` with the same criteria. |
| `failed` / `timed_out` | Use `fallback_if_failed`. Do NOT use the previously cited price as guaranteed. |

## Anti-patterns (DO NOT)

- DO NOT call this on every turn — only when the traveler is about to commit (quote request, summary, handoff with offer detail).
- DO NOT call this without a real `offer_id` from a prior `CatalogSearchResponse`.
- DO NOT silently update the recap price when freshness comes back changed — disclose it to the traveler first.
- DO NOT call this under `FALLBACK` if the offer was just shown this same turn.

## Golden conversation coverage

Not directly exercised by the current 6 golden conversations — but `GC-005` (provider unavailable) would benefit from `check_price_freshness` as a related scenario in a future TA-013 wave (e.g. "I checked back later, has the price changed?"). Eval gate today does not require this tool.
