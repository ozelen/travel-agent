# IRIX API Reference

Authoritative summary of the IRIX reseller APIs as consumed by Tour Agent.
Captured from the live ReDoc specs on 2026-06-04.

## Surfaces

| API | Spec | Primary use in Tour Agent |
|---|---|---|
| **Mapping** | https://reseller.travelzone.app/reseller/api/mapping/v1 | **Ingestion** — static reference data (countries, cities, airlines, hotel master data). This is what `data-ingestion` pulls on a schedule. |
| **Hotels** | https://reseller.travelzone.app/reseller/api/hotels/v1 | **Live request-time** — async/sync hotel search → results → prebook → book. Owned by Travel Catalog as MCP tools, NOT by data-ingestion. |
| **Flights** | https://reseller.travelzone.app/reseller/api/flights/v1 | **Live request-time** — search → results → offer details → book. Owned by Travel Catalog as MCP tools. |

> The Hotels and Flights APIs are stateful workflows keyed by a search-result key (`srk`) and have explicit `prebook` / `book` steps. They are intentionally NOT pre-ingested. Catalog calls them via its MCP tool surface during a conversation.

## Authentication

OAuth 2.0 — `client_credentials` grant for service-to-service calls.

```
POST https://reseller.travelzone.app/reseller/oauth2/token
Content-Type: application/x-www-form-urlencoded

grant_type=client_credentials
client_id=<IRIX_CLIENT_ID>
client_secret=<IRIX_CLIENT_SECRET>
scope=<space-separated scopes>
```

Response shape: `{ "access_token": "...", "token_type": "Bearer", "expires_in": <seconds>, ... }`.
Calls use `Authorization: Bearer <token>` and `Accept: application/hal+json`.

### Scopes

| API | Read | Write |
|---|---|---|
| Mapping | `read:mapping`, `read:mapping-components`, `read:mapping-archive` | — |
| Hotels | `read:hotels-search` | `write:hotels-book` |
| Flights | `read:flights-search` | `write:flights-book` |
| Reservations | `read:reservations`, `read:reservations-documents` | `write:reservations`, `write:reservations-switch-to-credit`, `write:reservations-air-void`, `write:reservations-air-refund`, `write:reservations-air-reissue` |

A single token can carry multiple scopes — request only the scopes a given worker actually needs (least privilege).

## Mapping API — endpoints used by ingestion

Base: `https://reseller.travelzone.app/reseller/api/mapping/v1`

Response envelope is HAL+JSON:

```jsonc
{
  "_embedded": { "<collection-name>": [ /* items */ ] },
  "_links":    { "self": {"href": "..."}, "first": {...}, "last": {...}, "next": {...}, "prev": {...} },
  "_page":        1,        // current page
  "_page_count":  42,       // total pages
  "_total_items": 207       // total items
}
```

Pagination: `?page=<N>&perPage=<M>`. `perPage` is server-capped (observed ceiling not documented; treat 100 as safe).

| Path | `_embedded` key | Loaded into | Scope |
|---|---|---|---|
| `/countries` | `countries` | `catalog_countries` | `read:mapping` |
| `/countries/{countryId}` | — (item) | (detail enrichment) | `read:mapping` |
| `/nationalities` | `nationalities` | `catalog_nationalities` | `read:mapping` |
| `/cities` | `cities` | `catalog_cities` | `read:mapping` |
| `/cities/{cityId}` | — | (detail enrichment) | `read:mapping` |
| `/locations` | `locations` | `catalog_locations` | `read:mapping` |
| `/regions` | `regions` | `catalog_regions` | `read:mapping` |
| `/airlines` | `airlines` | `catalog_airlines` | `read:mapping` |
| `/airlines/{code}` | — | (detail enrichment) | `read:mapping` |
| `/languages` | `languages` | `catalog_languages` | `read:mapping` |
| `/hotels` | `hotels` | `catalog_hotels` (master) | `read:mapping` |
| `/hotels/{id}/details` | — | `catalog_hotels` (detail) | `read:mapping` |
| `/hotels/{id}/images` | — | `catalog_hotel_images` | `read:mapping` |
| `/hotels/{id}/descriptions` | — | `catalog_hotel_descriptions` | `read:mapping` |
| `/hotels/{id}/categories` | — | `catalog_hotel_categories` | `read:mapping` |
| `/hotels/{id}/facilities` | — | `catalog_hotel_facilities` | `read:mapping` |
| `/hotels/types` | `types` | `catalog_hotel_types` | `read:mapping` |

For full-snapshot loads (initial sync, weekly rebuild), use the **Archive** endpoints with `read:mapping-archive` instead of paginating every list — much cheaper and consistent.

### Real response field shapes (from probe-irix samples)

**Country (`_embedded.countries[*]`)**

```jsonc
{
  "id":         4,            // IRIX internal numeric id
  "iso":        "AF",         // ISO 3166-1 alpha-2
  "name":       "Afghanistan",
  "services":   ["air", "hotel"],   // which travel verticals are supported
  "addedBy":    "2",          // metadata; not load-bearing
  "modifiedBy": "0",
  "_links":     { "self": { "href": "..." } }
}
```

**Airline (`_embedded.airlines[*]`)**

```jsonc
{
  "code":    "1T",                                       // IATA 2-char code
  "name":    "1Time",
  "logoUrl": "https://reseller.travelzone.app/reseller/ws/images/?type=air&url=1T.jpg",
  "addedBy": null, "modifiedBy": 6,
  "_links":  { "self": { "href": "..." } }
}
```

**City (`_embedded.cities[*]`)**

```jsonc
{
  "id":          7326,
  "name":        "&#039;S-GRAVENZANDE",   // HTML-entity-encoded in the wild — decode before storage
  "code":        null,                    // 3-letter code where known (often null for non-airport cities)
  "countryId":   153,                     // FK → /countries
  "geolocation": { "latitude": null, "longitude": null },
  "services":    ["hotel"],
  "_links":      { "self": { "href": "..." } }
}
```

**Hotel master (`_embedded.hotels[*]`)**

```jsonc
{
  "id":          1134022,
  "name":        " BILITOM HOTEL",   // trim before storage
  "address":     "", "telephone": "", "email": "", "fax": "", "zipCode": "",
  "stars":       4,                     // 1..5 (0 / null possible)
  "country":     { "id": 1, "iso": "IQ", "name": "Iraq" },
  "city":        { "id": 1, "name": "BAGHDAD", "countryId": 1 },
  "geolocation": { "latitude": null, "longitude": null },
  "recommended": false,
  "specialDeal": false,
  "_links":      { "self": { "href": ".../hotels/1134022/details" } }
}
```

Hotel details (`/hotels/{id}/details`) carry the long-form descriptions, structured facilities, images, etc. They are NOT included in `/hotels` list rows — fetch on demand or via the Archive.

### Normalization rules

These are the rules `ingest/providers/irix/normalize.py` should enforce:

- **Strings**: HTML-decode (`html.unescape`) and `.strip()` every user-visible string. `&#039;S-GRAVENZANDE` becomes `'S-GRAVENZANDE`.
- **Empty strings vs null**: IRIX returns `""` for absent contact info. Treat both as `None` in normalized form.
- **`stars`**: clamp into 0–5; `0` and `null` both mean "unrated".
- **`geolocation`**: drop the field entirely when both lat and lon are `null`. Never carry partials.
- **Foreign keys**: ingest `countries` BEFORE `cities`, `cities` BEFORE `hotels`. Validate FK existence at load time (DLQ on missing parent).
- **Provider envelope** stays under `provider_meta`: store `{"provider": "irix", "provider_id": <id>, "provider_url": <_links.self.href>}` per normalized row so we can refetch.
- **Pagination cursor**: persist `_page` and `_total_items` on the job-run record so a resumable sync is possible.

## Rate limiting

Every Mapping endpoint includes:

```
X-RateLimit-Limit:     <ceiling>
X-RateLimit-Remaining: <left>
X-RateLimit-Reset:     <epoch-seconds>
```

429 responses include `Retry-After`. The client MUST honor `Retry-After` and SHOULD pause new requests when `X-RateLimit-Remaining` is low (proportional backoff is enough — no need for a token bucket).

Mapping uses a dedicated bucket called `mapping-limiter` in the spec.

## Error responses

Standard problem+json:
- `400` Bad Request — bad query params, validation errors
- `401` Unauthorized — token missing / expired / scope mismatch → re-fetch token
- `404` Not Found — unknown id on a detail endpoint
- `429` Too Many Requests — backoff (`Retry-After`)
- `500` Internal Server Error — transient, retry with exponential backoff

## What this means for `infra/docker/fake-irix/`

The fake server must mirror:
- The HAL envelope (`_embedded.<plural>`, `_page`, `_total_items`)
- Realistic ID shapes (numeric for everything except airlines which use IATA codes)
- Rate-limit headers (so client tests can exercise backoff)
- `Authorization: Bearer ...` enforcement (any token accepted; reject if absent → 401)
- 429 path for one test fixture

Fixtures should be derived from the trimmed-down samples under
`infra/scripts/irix-samples/mapping/` (gitignored, regenerable via
`python infra/scripts/probe-irix.py`).
