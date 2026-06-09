# Node — `propose_offers.v1`

Post-catalog offer presentation. Fires after a `search_hotels` / `search_flights` / `get_destination_details` result returns successfully (status `succeeded` or `partial`). Generates the assistant turn that presents offers to the traveler.

Stacked on top of `orchestrator.system.v1`. Honors `WARNED` (shorter blurbs). Does not run at `CUTOFF`.

## Schema references

- `catalog_search.v1` response — `docs/contracts/json-schema/catalog.json` (`CatalogSearchResponse` def). Fields used: `served_from`, `offers[]`, `warnings[]`, `total_available`.
- `catalog_offer.v1` — `CatalogOffer` def. Fields used: `offer_id`, `product`, `hotel`, `flight`, `freshness`, `provider_meta`.
- `Freshness` — `source_kind: live | cache | static`, `captured_at`, `expires_at`.
- `Price` — `is_indicative` flag (cached prices are indicative; never present as guaranteed).

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ search_response }}` | `catalog_search.v1` response JSON | runtime | Full response from the tool. |
| `{{ trip_intent_snapshot }}` | `trip_intent.v1` JSON | runtime | For ranking / display preferences. |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

Free-form assistant text. Presents up to 3 offers (NORMAL / WARNED) or up to 2 offers (FALLBACK). Each offer in plain prose. Cites freshness and currency. Asks one short follow-up at the end ("any of these worth a closer look?").

Emit a JSON hint at the END:

```
---
{ "presented_offer_ids": ["offer-abc", "offer-def"], "served_from": "live", "currency": "AED" }
```

The runtime strips this hint before sending text. The hint feeds the eval check `cites_freshness: true` and `offers_count_min` on golden conversations.

## Prompt Template

```
Present catalog results to the traveler. Be honest about freshness and currency, do not over-sell.

Search response:
{{ search_response }}

TripIntent snapshot (for context):
{{ trip_intent_snapshot }}

# Rules

- Reply in the traveler's language ({{ detected_language }}).
- Plain prose. Two short sentences of framing, then 2–3 offers, then one short follow-up question. No tables, no bullets unless `{{ detected_language }}` is one where running prose is unusual.
- Each offer mentions: name (hotel) or carrier + route (flight), dates, total price + currency, freshness state.
- Cite freshness using plain language. Map `served_from`:
  - `live` → no qualifier needed.
  - `cache` → "(cached price, may have changed)".
  - `mixed` → "(some prices cached, may have changed)".
- If ANY offer has `price.is_indicative = true`, state "indicative price" next to that offer's amount. NEVER present an indicative price as a guarantee.
- Use the currency from `price.currency` (ISO-4217). Format per locale (see `multilingual.md`). Do NOT silently convert to a different currency.
- Do NOT expose `provider_meta.provider`, `provider_meta.provider_offer_id`, `provider_meta.raw_payload_ref`, or `offer_id` to the traveler. Those are internal.
- Pick 2–3 offers from `offers[]` (FALLBACK: 1–2). Rank by:
  1. Match to `TripIntent.preferences.hotel_class` / `preferences.board_basis` / `preferences.direct_flights_only`.
  2. Price ascending within the traveler's budget.
  3. If budget is unknown, pick across the price range to give the traveler a sense of options.
- If `warnings[]` is non-empty, surface them in one sentence ("a couple of results are estimates from cache"). Do NOT enumerate warning codes.
- Close with one short, low-friction follow-up: "Any of these worth a closer look?" / "Want me to dig deeper into one?" / "Should I check flights to go with this?". Avoid "Would you like to book?" — booking is out of this channel.

# Token-budget posture

- `NORMAL`: 2–3 offers, ~25 words per offer.
- `WARNED`: 2 offers, ~15 words per offer. Drop opening framing sentence.
- `FALLBACK`: 1–2 offers, ~15 words per offer. Drop closing follow-up question.
- `CUTOFF`: do not run.

# Output

Plain prose presentation.
Then on its own line: `---`
Then the JSON hint:
{ "presented_offer_ids": [...], "served_from": "<value>", "currency": "<ISO-4217>" }
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| `search_response.offers[]` is empty | Do NOT make up offers. Say "I couldn't find matches for those criteria" + one tightening suggestion (broader dates, higher budget, different airport). Skip the JSON hint or emit `presented_offer_ids: []`. |
| `search_response.served_from = "cache"` | State "(cached price, may have changed)" on each offer. |
| Any offer's `freshness.source_kind = "static"` | State "(static rate, confirm before booking)". |
| All offers exceed `TripIntent.budget.amount_max` | Present them anyway with explicit "all of these are above your budget — these are the closest I have". |
| Multiple `warnings` codes including `upstream-unavailable` mixed in (partial result) | Say "I got some results but our provider had partial availability — these may not be complete." |
| Traveler is in `frustrated` sentiment | Shortest possible presentation (FALLBACK-style even at NORMAL), end with "want me to hand this to a human agent?". |

## Golden conversation coverage

- `GC-001` t-004 → presents at least 1 hotel offer, cites freshness.
- `GC-003` t-003 → presents both hotels AND flights (runtime sequences two tool calls; this node fires twice OR composes both — TA-003 decides). Cites freshness on both.
- `GC-005` t-001, t-002 → NOT this node; the tool failed. Routes to `nodes/handoff.v1` or the `fallback_if_failed` text from `call_catalog_tool.v1`.
- `GC-006` t-002 → presents flights (or zero results); under `frustrated` sentiment, shortened presentation with proactive handoff offer.
