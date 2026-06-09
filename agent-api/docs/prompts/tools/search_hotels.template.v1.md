# Tool Template — `search_hotels` (v1)

MCP tool exposed by Travel Catalog. Returns hotel offers matching a normalized search request. The Catalog enforces freshness rules — Agent API never bypasses them.

Used by `nodes/call_catalog_tool.v1.md` to issue a search; results consumed by `nodes/propose_offers.v1.md`.

## Tool description (LLM-facing, narrow)

```
search_hotels — search the authorized hotel catalog for offers that match a destination, date range, party, and optional preferences. Returns ranked offers with freshness metadata. Use when the traveler wants to see hotel options. Requires: destination (IATA or city), check-in date, check-out date, traveler composition. Optional: hotel class, board basis, budget, refundable-only flag.

Do NOT use to confirm a destination exists, to fetch destination facts (use get_destination_details), or to re-check a price you've already shown (use check_price_freshness).
```

## Args schema

- `args_schema_ref`: `catalog_search.v1` (`docs/contracts/json-schema/catalog.json`, `CatalogSearchRequest` def with `product = "hotel"`).
- Body shape (the assistant emits the body; runtime wraps in `mcp_tool_call.v1`):

```
{
  "schema_version": "catalog_search.v1",
  "request_id": "<UUID, runtime-generated>",
  "product": "hotel",
  "locale": "<BCP-47>",
  "currency": "<ISO-4217>",
  "hotel": {
    "destination": { "iata": "...", "city": "...", "country_code": "..." },
    "check_in": "YYYY-MM-DD",
    "check_out": "YYYY-MM-DD",
    "travelers": [{"age_band": "adult"}, ...],
    "rooms": <int>,
    "hotel_class_min": <1..5>,
    "board_basis": "<room_only|breakfast|half_board|full_board|all_inclusive>",
    "budget": {"amount_max": <num>, "currency": "<ISO-4217>", "per": "total|per_person|per_night"},
    "must_be_refundable": <bool>
  },
  "max_results": <int, default 20>,
  "sort": "recommended",
  "max_age_seconds": <int, optional>
}
```

## Example assistant invocations

### Example 1 — covered: `GC-001` t-004

TripIntent state: destination HKT, dates 2026-08-10 to 2026-08-18, 4 travelers (2 adults, 2 children), board half_board, budget 8000 AED total, hotel_class mid.

```json
{
  "decision": "call_tool",
  "tool_name": "search_hotels",
  "tool_version": "v1",
  "args_schema_ref": "catalog_search.v1",
  "args": {
    "schema_version": "catalog_search.v1",
    "request_id": "{{ runtime_request_id }}",
    "product": "hotel",
    "locale": "en",
    "currency": "AED",
    "hotel": {
      "destination": { "iata": "HKT", "city": "Phuket", "country_code": "TH" },
      "check_in": "2026-08-10",
      "check_out": "2026-08-18",
      "travelers": [
        {"age_band": "adult"},
        {"age_band": "adult"},
        {"age_band": "child"},
        {"age_band": "child"}
      ],
      "rooms": 2,
      "hotel_class_min": 3,
      "board_basis": "half_board",
      "budget": {"amount_max": 8000, "currency": "AED", "per": "total"}
    },
    "max_results": 10,
    "sort": "recommended"
  },
  "reason": "Traveler asked to see hotel options; all required fields present.",
  "fallback_if_failed": "I can't get live availability for Phuket right now — I can save your request or try again in a moment."
}
```

### Example 2 — covered: `GC-003` t-003 (hotel side of the dual call)

TripIntent state: destination IST, dates 2026-10-23 to 2026-10-26, 2 adults, board all_inclusive, hotel_class upscale, budget 6000 AED.

```json
{
  "decision": "call_tool",
  "tool_name": "search_hotels",
  "tool_version": "v1",
  "args_schema_ref": "catalog_search.v1",
  "args": {
    "schema_version": "catalog_search.v1",
    "request_id": "{{ runtime_request_id }}",
    "product": "hotel",
    "locale": "en",
    "currency": "AED",
    "hotel": {
      "destination": { "iata": "IST", "city": "Istanbul", "country_code": "TR" },
      "check_in": "2026-10-23",
      "check_out": "2026-10-26",
      "travelers": [{"age_band": "adult"}, {"age_band": "adult"}],
      "rooms": 1,
      "hotel_class_min": 4,
      "board_basis": "all_inclusive",
      "budget": {"amount_max": 6000, "currency": "AED", "per": "total"}
    },
    "max_results": 10,
    "sort": "recommended"
  },
  "reason": "Traveler asked for hotels and flights side by side; upscale + all_inclusive specified.",
  "fallback_if_failed": "I can't reach hotel availability for Istanbul right now — I can try again or save your request."
}
```

### Example 3 — minimal required fields (no budget, no preferences)

```json
{
  "decision": "call_tool",
  "tool_name": "search_hotels",
  "tool_version": "v1",
  "args_schema_ref": "catalog_search.v1",
  "args": {
    "schema_version": "catalog_search.v1",
    "request_id": "{{ runtime_request_id }}",
    "product": "hotel",
    "locale": "en",
    "currency": "USD",
    "hotel": {
      "destination": { "city": "Lisbon", "country_code": "PT" },
      "check_in": "2026-09-12",
      "check_out": "2026-09-15",
      "travelers": [{"age_band": "adult"}],
      "rooms": 1
    },
    "max_results": 10,
    "sort": "recommended"
  },
  "reason": "Solo traveler, basic search.",
  "fallback_if_failed": "I can't reach hotel availability for Lisbon right now."
}
```

## Handling tool results

The runtime returns a `catalog_search.v1` response with `served_from`, `offers[]`, `warnings[]`. Pass to `nodes/propose_offers.v1.md`.

| Result state | What to do |
| --- | --- |
| `status = "succeeded"`, `served_from = "live"` | Route to `propose_offers.v1`. No special handling. |
| `status = "succeeded"`, `served_from = "cache"` | Route to `propose_offers.v1`. Display state requires the cache disclaimer per `propose_offers.v1`. |
| `status = "succeeded"`, `served_from = "mixed"` | Route to `propose_offers.v1`. Per-offer freshness disclaimers from `freshness.source_kind`. |
| `status = "succeeded"`, `offers[]` empty | `propose_offers.v1` handles the "no matches" path. Suggest broadening criteria, do NOT invent offers. |
| `status = "partial"` | Route to `propose_offers.v1` with a "partial results" note from `warnings[]`. |
| `status = "failed"`, `error.code = "upstream-unavailable"` | Use `fallback_if_failed`. Route to refusal `R-PROVIDER-FAILED`. Under `NORMAL`, one retry permitted on next turn if traveler asks. See `GC-005` t-001 / t-002. |
| `status = "failed"`, `error.code = "freshness-stale"` | Same as `upstream-unavailable`. Do NOT show stale prices as guaranteed (MVP rule). |
| `status = "timed_out"` | Same as `upstream-unavailable`. |
| `status = "denied"` | Internal authorization failure. Use `fallback_if_failed`. Runtime logs; assistant must NOT explain the auth detail. |
| `status = "rate_limited"` | Use `fallback_if_failed`. Suggest waiting briefly. |

## Anti-patterns (DO NOT)

- DO NOT paraphrase a cached price as "the price is X". Always carry the cache / indicative qualifier through to the traveler text (rule lives in `propose_offers.v1`).
- DO NOT silently translate a tool failure into a different presentation (e.g. "no matches"). Failure ≠ empty result.
- DO NOT expose `provider_meta.provider`, `provider_meta.provider_offer_id`, `provider_meta.raw_payload_ref`, or internal `offer_id` to the traveler.
- DO NOT invent `hotel_class_min` higher than `TripIntent.preferences.hotel_class` implies. Map: budget→2, mid→3, upscale→4, luxury→5.
- DO NOT include `must_be_refundable: true` unless the traveler stated it or `TripIntent.constraints.must_be_refundable` is set.
- DO NOT send budget without a currency.
- DO NOT call `search_hotels` again within the same turn after `failed` / `timed_out` if `{{ token_budget_state }}` is `FALLBACK` (cap = 0 retries per turn). Under `NORMAL`, cap = 1 retry per turn.

## Golden conversation coverage

- `GC-001` t-004 — Example 1 above.
- `GC-003` t-003 — Example 2 above (paired with `search_flights`).
- `GC-005` t-001, t-002 — failure path; same args, two attempts.
