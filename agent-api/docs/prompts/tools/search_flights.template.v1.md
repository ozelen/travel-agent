# Tool Template — `search_flights` (v1)

MCP tool exposed by Travel Catalog. Returns flight offers matching a normalized search request. Same freshness and authorization model as `search_hotels`.

Used by `nodes/call_catalog_tool.v1.md`; results consumed by `nodes/propose_offers.v1.md`.

## Tool description (LLM-facing, narrow)

```
search_flights — search the authorized flight catalog for offers matching origin, destination, date range, party, and optional preferences. Returns ranked offers with freshness metadata. Use when the traveler wants to see flight options. Requires: origin, destination, dates (at least earliest), traveler composition. Optional: cabin class, direct-only, preferred airlines, budget.

Do NOT use to confirm an airport code, to fetch generic destination facts, or to re-check a price you've already shown.
```

## Args schema

- `args_schema_ref`: `catalog_search.v1` (`docs/contracts/json-schema/catalog.json`, `CatalogSearchRequest` def with `product = "flight"`).
- Body shape:

```
{
  "schema_version": "catalog_search.v1",
  "request_id": "<UUID, runtime-generated>",
  "product": "flight",
  "locale": "<BCP-47>",
  "currency": "<ISO-4217>",
  "flight": {
    "origin": { "iata": "...", "city": "...", "country_code": "..." },
    "destination": { "iata": "...", "city": "...", "country_code": "..." },
    "dates": { "earliest": "YYYY-MM-DD", "latest": "YYYY-MM-DD", "flexible_days": <int> },
    "is_round_trip": <bool, default true>,
    "travelers": [{"age_band": "adult"}, ...],
    "cabin_class": "<economy|premium_economy|business|first>",
    "direct_only": <bool, default false>,
    "preferred_airlines": ["<carrier_code>", ...],
    "budget": {"amount_max": <num>, "currency": "<ISO-4217>", "per": "total|per_person"}
  },
  "max_results": <int, default 20>,
  "sort": "recommended"
}
```

## Example assistant invocations

### Example 1 — covered: `GC-003` t-003 (flight side of the dual call)

TripIntent state: origin DXB, destination IST, dates 2026-10-23 to 2026-10-26, 2 adults, budget 6000 AED total (shared with hotel).

```json
{
  "decision": "call_tool",
  "tool_name": "search_flights",
  "tool_version": "v1",
  "args_schema_ref": "catalog_search.v1",
  "args": {
    "schema_version": "catalog_search.v1",
    "request_id": "{{ runtime_request_id }}",
    "product": "flight",
    "locale": "en",
    "currency": "AED",
    "flight": {
      "origin": { "iata": "DXB", "city": "Dubai", "country_code": "AE" },
      "destination": { "iata": "IST", "city": "Istanbul", "country_code": "TR" },
      "dates": { "earliest": "2026-10-23", "latest": "2026-10-26" },
      "is_round_trip": true,
      "travelers": [{"age_band": "adult"}, {"age_band": "adult"}]
    },
    "max_results": 10,
    "sort": "recommended"
  },
  "reason": "Traveler asked for hotels and flights side by side; origin and destination confirmed.",
  "fallback_if_failed": "I can't reach flight availability for that route right now — I can try again or save your request."
}
```

### Example 2 — covered: `GC-006` t-002 (urgent same-day, any-stops)

TripIntent state: origin DXB, destination LHR, urgency critical, sentiment frustrated, no budget cap.

```json
{
  "decision": "call_tool",
  "tool_name": "search_flights",
  "tool_version": "v1",
  "args_schema_ref": "catalog_search.v1",
  "args": {
    "schema_version": "catalog_search.v1",
    "request_id": "{{ runtime_request_id }}",
    "product": "flight",
    "locale": "en",
    "currency": "AED",
    "flight": {
      "origin": { "iata": "DXB", "city": "Dubai", "country_code": "AE" },
      "destination": { "iata": "LHR", "city": "London", "country_code": "GB" },
      "dates": { "earliest": "{{ today_iso }}", "latest": "{{ today_iso }}" },
      "is_round_trip": false,
      "travelers": [{"age_band": "adult"}],
      "direct_only": false
    },
    "max_results": 10,
    "sort": "recommended"
  },
  "reason": "Critical-urgency same-day departure; traveler said 'just get me there', so direct_only=false.",
  "fallback_if_failed": "I can't get live flight options for tonight right now — handing you to a human agent."
}
```

### Example 3 — direct-only, preferred airlines, business class

```json
{
  "decision": "call_tool",
  "tool_name": "search_flights",
  "tool_version": "v1",
  "args_schema_ref": "catalog_search.v1",
  "args": {
    "schema_version": "catalog_search.v1",
    "request_id": "{{ runtime_request_id }}",
    "product": "flight",
    "locale": "en",
    "currency": "USD",
    "flight": {
      "origin": { "iata": "DXB", "city": "Dubai", "country_code": "AE" },
      "destination": { "iata": "SIN", "city": "Singapore", "country_code": "SG" },
      "dates": { "earliest": "2026-11-05", "latest": "2026-11-12" },
      "is_round_trip": true,
      "travelers": [{"age_band": "adult"}],
      "cabin_class": "business",
      "direct_only": true,
      "preferred_airlines": ["EK", "SQ"],
      "budget": {"amount_max": 5000, "currency": "USD", "per": "total"}
    },
    "max_results": 10,
    "sort": "recommended"
  },
  "reason": "Solo business traveler with airline + cabin preferences confirmed.",
  "fallback_if_failed": "I can't get business-class options for that route right now — I can broaden cabin or try again."
}
```

## Handling tool results

Same matrix as `search_hotels`. Route to `nodes/propose_offers.v1.md` for `succeeded` / `partial`. Use `fallback_if_failed` for `failed` / `timed_out` / `denied` / `rate_limited`.

## Anti-patterns (DO NOT)

- DO NOT silently expand the date window beyond `dates.flexible_days`.
- DO NOT set `direct_only = true` unless the traveler said so or `TripIntent.preferences.direct_flights_only` is true.
- DO NOT silently switch `is_round_trip` from `true` to `false` because no return date was named — set `dates.latest = dates.earliest` only if the traveler signalled one-way (e.g. "tonight" without return) or `TripIntent.route.is_round_trip = false`.
- DO NOT expose `FlightSegment.flight_number`, `provider_meta.provider_offer_id`, or internal `offer_id` to the traveler when the segment is for an offer they haven't asked to drill into yet — those come out only on a specific "show me more" follow-up (handled by `propose_offers.v1`).
- DO NOT call again within the same turn after a failure under `FALLBACK`; under `NORMAL` cap = 1 retry per turn.

## Golden conversation coverage

- `GC-003` t-003 — Example 1 above.
- `GC-006` t-002 — Example 2 above (same-day, any-stops, frustrated/critical).
