# Agentic hotel search — design proposal

Goal: the agent fields natural-language queries like *"find something near the
beach up to $100 per night for four people"* and returns a shortlist with real
prices. The catalog is hot enough that the first 95% of every conversation
happens against local data; live IRIX calls only fire when the agent needs
fresh prices or new availability.

This document grounds the design in what the real IRIX surface actually
provides (verified against the live API on 2026-06-04) and lays out the
pipeline as concrete cache tiers, MCP tools, and work-item slices.

---

## 1. What each API actually gives us

| Need | API | Endpoint | Latency | Volatility |
|---|---|---|---:|---|
| Hotel master rows (id, name, geo, stars, country/city) | Mapping | `/mapping/v1/hotels` + Archive | seconds (archive), minutes (HTTP) | months |
| Static hotel categories (Beach Resort, City Hotel, …) | Mapping | `/mapping/v1/hotels/{id}/categories` | per-hotel HTTP | months |
| Static hotel facilities (Pool, Beach Access, Wi-Fi, …) | Mapping | `/mapping/v1/hotels/{id}/facilities` | per-hotel HTTP | months |
| Hotel free-text descriptions (multilingual) | Mapping | `/mapping/v1/hotels/{id}/descriptions` | per-hotel HTTP | months |
| Hotel images | Mapping | `/mapping/v1/hotels/{id}/images` | per-hotel HTTP | months |
| Live prices + availability | Hotels | `/hotels/v1/search/{sync,start}` | 5–60s | minutes |
| Per-hotel offer details | Hotels | `/hotels/v1/search/results/{srk}/hotels/{idx}/offers` | 1–2s | minutes |
| Refundable / non-refundable, board basis, room mix | Hotels | per-offer detail | 1s | minutes |
| Pre-book (lock price for booking) | Hotels | `/…/rooms/prebook` | 2–5s | seconds (offer-bound) |

What this means concretely:

- **Hotel master data** is what we already have — 1.1M rows in `catalog_hotels`.
  This is the universe the agent searches over.
- **Static enrichment** (categories / facilities / descriptions) is *per-hotel
  pull*. There is no bulk endpoint other than the Archive workflow (webhook,
  5–60 min, hotelDetails subfolder). At 1.1M hotels, exhaustive enrichment is
  not the right starting point — we enrich on demand.
- **Live offers** keys off either (a) a known list of ≤200 hotel IDs (sync), or
  (b) a destination — city / location / region / **geofence (lat+lon+radius)**.
  Geofence is the one that lets us answer "near the beach in Antalya".
- **Real filters** at search-result time are rich: `priceRange`, `geofence`,
  `hotelFacilityIds`, `hotelCategoryIds`, `hotelTypeIds`, `boardBasis`,
  `excludeNonRefundable`, `hotelClassifications` (stars). The agent can narrow
  an existing `srk` without re-running the search.

### Confirmed live (2026-06-04)
- OAuth `read:hotels-search` token: ✓
- `POST /hotels/v1/search/sync` accepts up to 200 hotel ids, returns
  `{ hotels, srk, tokens, _links }`. Empty `hotels` when no supplier has
  availability (status is still 200; we treat as "no live offer").
- `POST /hotels/v1/search/start` accepts a destination object; returns
  `{ srk, tokens.async, status, progress, countHotels, countOffers }`.
- The handshake to read `/search/progress` and `/search/results/{srk}` needs a
  *results token* distinct from the `tokens.async` returned by start. The
  spec's "Search (asynchronous)" tag covers this dance — to be locked down
  in implementation.

---

## 2. Cache tiers

We split storage so the catalog stays read-fast and live data has clear TTLs.

```
            ┌──────────── catalog_db (Postgres) ────────────┐
            │                                                │
            │  catalog_hotels (1.1M, durable, weeks-stale)   │
            │  catalog_hotel_categories  (per-hotel, days)   │  STATIC
            │  catalog_hotel_facilities  (per-hotel, days)   │  ENRICHMENT
            │  catalog_hotel_descriptions  (per-hotel, days) │
            │  catalog_hotel_images        (per-hotel, days) │
            │                                                │
            │  catalog_hotel_taxonomy   (id→name globals)    │
            │                                                │
            │  catalog_offer_snapshots  (price+room mix)     │  DYNAMIC,
            │     row TTL: 15min default, configurable       │  durable
            │     keyed on (hotel_id, search_fingerprint)    │  for analytics
            │                                                │
            │  catalog_search_runs  (srk, parameters, state) │
            └────────────────────────────────────────────────┘

            ┌─────────────────── redis ──────────────────────┐
            │                                                │
            │  search:fingerprint:<hash> → srk     (10 min)  │  warm path:
            │  search:srk:<srk>:state → JSON       (30 min)  │  in-flight
            │  search:srk:<srk>:offers:<page> →    (15 min)  │  searches +
            │     ordered hotel index page                    │  hot offers
            │                                                │
            │  hotel:<id>:offer:<fp> →            (15 min)   │
            │     {min_price, currency, board,                │
            │      refundable, cached_at}                     │
            │                                                │
            │  shortlist:<conversation_id>:<turn> →           │  agent
            │     [hotel_id, …]                  (24 h)       │  state
            └────────────────────────────────────────────────┘

            ┌──────────── vector store (pgvector) ──────────┐
            │  hotel_embeddings(hotel_id, lang, vec, dims)   │  semantic
            │     populated from catalog_hotel_descriptions   │  layer
            │     IVFFlat index, cosine                       │  ("beach")
            └────────────────────────────────────────────────┘
```

**Search fingerprint** = `sha1(destination + checkIn + checkOut + occupancy +
sellingChannel)`. Same fingerprint within TTL → reuse the existing `srk` and
its cached offers. Different fingerprint → new IRIX call.

---

## 3. Agent-facing MCP tool surface

The LLM doesn't see the cache layout. It sees four focused MCP tools owned by
Travel Catalog (per S-004), with strict schemas, audit logging, and authz at
the boundary. All four return data conforming to TA-002 contracts.

### `catalog.find_hotels_local`
**Cold lookup, no network, sub-50ms.** Filters the catalog by structured
criteria the agent extracted from the user. Returns hotel IDs + master fields,
no prices.

Input:
```jsonc
{
  "destination": { "city_natural_key": "irix:city:65" }  // OR geofence OR location
                | { "geofence": {"lat": 36.85, "lon": 30.78, "radius_km": 5} },
  "min_class": 3, "max_class": 5,                         // optional
  "facility_ids": [55915, 12345],                         // optional
  "category_ids": [389],                                  // "Beach Resort" etc.
  "name_contains": "rotana",                              // optional
  "page_size": 50, "page": 1
}
```

Returns a `LocalHotelCandidates` page: `[{ hotel_id, name, stars, lat, lon,
country_iso, city_id, facility_summary: ["pool", "beach"], category_summary:
["beach_resort"] }, ...]`. Bounds the universe so subsequent live calls stay
under the 200-ID limit of `/search/sync`.

### `catalog.shortlist_with_prices`
**Warm path.** Given a candidate list + trip dates + occupancy, returns offers.
Reads cache first (Redis + `catalog_offer_snapshots`); on miss, calls
`/hotels/v1/search/sync` for IDs not in cache. Stamps `freshness` per row so
the LLM never confuses an indicative price with a guarantee.

Input:
```jsonc
{
  "hotel_ids": ["irix:hotel:522775", ...],   // ≤200
  "checkIn": "2026-07-04", "checkOut": "2026-07-06",
  "occupancy": { "rooms": [{ "adults": 2, "children_ages": [10] }],
                 "leader_nationality_iso": "US" },
  "currency": "EUR",
  "max_price_per_night": 100,                // post-filter
  "board_basis": ["BB", "HB"],               // optional
  "refundable_only": true                    // optional
}
```

Returns `CatalogSearchResponse` from TA-002 with normalized `CatalogOffer`s.

### `catalog.search_destination_live`
**Cold path for geo searches not bounded by hotel IDs.** Wraps the async
`/search/start → /search/progress → /search/results/{srk}` dance. Used when
the agent has a destination (geofence / city) but no candidate list, or
needs the full faceted results IRIX builds. Returns immediately with a
`search_run_id`; subsequent calls page through results.

Input: same as `shortlist_with_prices` except `destination` instead of
`hotel_ids`. Output: `{ search_run_id, status, progress, total_hotels,
total_offers, page_token }` (plus pageable `offers`).

### `catalog.refine_search`
**Cheap refinement on an already-running search.** Wraps the rich query
parameters on `/search/results/{srk}` — `priceRange`, `geofence`,
`hotelFacilityIds`, `hotelCategoryIds`, `boardBasis`, `excludeNonRefundable`,
`sortField`. No new IRIX search; reuses the `srk`.

Input: `{ search_run_id, filters: {price_max: 100, facilities: [...], ...},
sort: "price", per_page: 20 }`. Output: a paged subset of the same offers.

### Composition the LLM uses

```
user: "find a 4-star beach hotel near Antalya, max $100/night, 4 adults"
  ↓ TA-015 extract_trip_intent → TripIntent.v1
  ↓ catalog.find_hotels_local(geofence=Antalya±10km, min_class=4,
                              facility_ids=[<beach_*>],
                              category_ids=[<beach_resort>])
  → 87 candidates
  ↓ catalog.shortlist_with_prices(hotel_ids=top_50_by_distance,
                                  checkIn, checkOut, occupancy,
                                  max_price_per_night=100,
                                  currency=USD)
  → 12 offers with live prices
  ↓ rank + present
```

If `find_hotels_local` returns 0 candidates because no facility/category data
is loaded yet for that area, the agent falls back to
`catalog.search_destination_live(geofence=…)` and then `refine_search` with
the live IRIX filters.

---

## 4. The "near the beach" problem

"Beach" is not a single IRIX field. We have three signals, ranked by precision:

1. **Categorical (best, deterministic).** `/mapping/v1/hotels/{id}/categories`
   returns category IDs like *Beach Resort*, *Beach Hotel*, *Seaside Resort*.
   Build a curated mapping table `intent_tag → [category_id, ...]` that the
   agent uses for `category_ids` in `find_hotels_local`. Coverage will be
   uneven across the 1.1M hotels — many have empty category arrays in the
   live probe.
2. **Facility-based.** `/mapping/v1/hotels/{id}/facilities` exposes
   per-facility flags like *Private beach*, *Beach access*, *Beach umbrella
   service*. Same curated `intent_tag → [facility_id, ...]` mapping.
3. **Geo proximity.** Beach-near-me is also a geo question. We can pre-tag
   hotels within N km of a coastline polygon (PostGIS + OSM coastlines once),
   or just rely on `geofence` searches over coastal cities.
4. **Semantic over descriptions (catch-all).** When neither category nor
   facility data covers the intent (think: "good for honeymoons", "kid
   friendly", "walkable old town"), embed `descriptions.descriptionFull` per
   hotel into pgvector. Agent embeds the user phrase, cosine-ranks
   candidates, intersects with the cold filter.

First implementation uses 1 + 2 only (deterministic, requires only the
mapping ingest path). 3 and 4 are stretch goals once descriptions are loaded
at scale.

---

## 5. Concrete first build (3 work items)

### TA-017 — Static hotel enrichment loader
- Add `catalog_hotel_categories`, `catalog_hotel_facilities`,
  `catalog_hotel_descriptions`, `catalog_hotel_taxonomy` tables.
- New Celery tasks (provider-agnostic + IRIX impl):
  `enrich_hotel_static(hotel_id)` and `backfill_hotel_static_for_country(iso)`.
- Each task pulls `/categories`, `/facilities`, `/descriptions` per hotel
  (3 HTTP calls + idempotent upsert). Default schedule: lazy — only run when
  the agent encounters a hotel without enrichment. A nightly job enriches the
  N most-searched hotels.
- Stretch: also pull `/images` (URLs only — we don't host the binaries).

### TA-018 — Hotels MCP search tool (live)
- The four MCP tools above, owned by Travel Catalog (`src/travel_catalog/apps/mcp_tools/`).
- Adapter package under `travel_catalog/integrations/irix/` (mirror the
  ingestion side but in Catalog's request path): OAuth token cache, sync +
  async client with the `srk`/token handshake, normalization to TA-002
  `CatalogSearchResponse`.
- Stripping: outputs never leak `srk`, `packageToken`, supplier names, raw
  cost margin — per S-004.
- Caches: `catalog_offer_snapshots` (durable) + Redis (hot). TTL configurable
  per-currency / per-destination.

### TA-019 — Semantic enrichment (optional / iteration 2)
- pgvector extension (already a flagged open question in `infra/docker/postgres/init.sql`).
- `hotel_embeddings(hotel_id, lang, vec)` populated from descriptions via a
  small embedding-call worker.
- Add `semantic_query: "near the beach"` to `find_hotels_local`; ranks by
  cosine, intersects with structured filters.

Out of scope until later:
- Live booking flow (`prebook` / `book` / `payment`). The shortlist agent
  never books — handoff to human agent triggers booking outside this loop.
- Multilingual descriptions (load `language=en_GB` first; other languages
  later).
- Coastal-polygon pre-tagging (geo route #3 above).

---

## 6. Operational and policy decisions to lock

| Decision | Owner | Why it matters |
|---|---|---|
| Default `currency` for stored offers | Product | Mixed currency in `catalog_offer_snapshots` complicates dedup; pick one canonical (USD?) and store original alongside. |
| `sellingChannel` value to use | Business | Affects rates; `B2B` is the spec example. |
| TTL on `catalog_offer_snapshots` | Eng + Finance | Trade-off: longer TTL = fewer IRIX calls, more stale-price risk. Start 15 min. |
| Supplier visibility in MCP outputs | S-009 / S-004 | Spec returns supplier identity in some shapes — strip before LLM sees them. |
| Geofence default radius for natural-language "near X" | Product | 5 km? 10 km? Configurable per locale. |
| Per-conversation IRIX call budget | TA-010 cost controls | "Beach hotel near Antalya" shouldn't trigger 5 IRIX searches if the first returns enough. Cap and log. |
| Eligible nationalities | Business | Some rates are nationality-gated; need a default and a way to override. |

---

## 7. Open implementation question (carry into TA-018)

The async search results-token handshake: `POST /hotels/v1/search/start`
returns `tokens.async` (a JWT), but `/search/progress?srk=…&token=…` and
`/search/results/{srk}?token=…` reject that token with "Signature verification
failed". The spec's "Search (asynchronous)" tag describes the workflow but the
exact token to pass on the read side wasn't clear from a 20-minute probe. Two
likely paths:
1. There is a separate `/search/async/{srk}` GET that issues a `searchResults`
   token once the async run is sufficiently progressed. Try that first.
2. The token comes back from `/search/start` in a header (`Location:` or a
   custom one) rather than the JSON body.

This is implementation-time work for TA-018, not a blocker for the design.

---

## 8. What we already have that this builds on

- `catalog_hotels` — 1.1M IRIX-shaped master rows.
- `catalog_countries / cities / locations / airlines / nationalities /
  languages` — full reference set, used for resolving destination input and
  nationality codes.
- `data-ingestion/docs/providers/irix.md` — auth, scope, HAL envelope,
  rate-limit semantics. Same OAuth client + scopes (`read:hotels-search`,
  `read:hotels-search`+`write:hotels-book` for prebook/book later) reused
  here.
- TA-002 contracts (`catalog.v1`, `provider_meta`, `freshness`) — every
  MCP tool output is shaped against these; we don't invent new payload
  shapes.
- `data-ingestion/src/ingest/loaders/upsert.py` upsert helpers and the
  `(provider, natural_key)` idempotency pattern — reuse for
  `catalog_offer_snapshots` and the static-enrichment tables.

---

## 9. Where this lives

This document: `docs/agentic-search/README.md`. New tables landed by TA-017
get documented in `travel-catalog/docs/db-schema.md`. MCP tool schemas land
in `docs/contracts/json-schema/mcp_tool_call.json` (already TA-002's home).
