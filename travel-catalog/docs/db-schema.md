# Travel Catalog — `catalog_db` Schema Outline

Status: Draft (TA-004). Cross-references TA-002 `catalog.json` field names.

This document mirrors the Django models in `src/travel_catalog/apps/*/models.py`. If a model field is added or renamed, update this doc in the same commit.

## Ownership

- Logical database: `catalog_db` (single Postgres, separate logical DB from `agent_db`).
- Owner service: `travel-catalog`.
- Only Travel Catalog code writes to these tables. Data Ingestion (TA-006) writes through Travel Catalog's service layer, not directly.

## Entity overview

```
Destination -+--< Hotel -+--< Room
             |           |
             |           +--< PriceSnapshot
             |
             +--< Airport
                    ^
                    |
                  Airline (independent reference table)

ProviderMapping  → (Hotel | Destination | Airport | Airline)
RouteMapping     → (origin_airport_iata, destination_airport_iata)
SearchCache      → independent (keyed by request_hash)
AuditLogEntry    → independent
```

## Tables

### `destinations_destination`
Maps to TA-002 `Location` (`country_code`, `region`, `city`, `name`, `catalog_ref`).
- `id` UUID PK
- `catalog_ref` UNIQUE — stable opaque id surfaced via MCP
- `name`, `country_code` (ISO 3166-1 alpha-2), `region`, `city`
- `alternate_names` JSON list
- `primary_airport_iata` (3 chars)
- `is_active` BOOL, `created_at`, `updated_at`
- Indexes: `(country_code, city)`, `(catalog_ref)`

### `destinations_airport`
Maps to TA-002 `FlightSegment.departure_airport` / `arrival_airport`.
- `id` UUID PK
- `iata` UNIQUE (3 chars), `icao` (4 chars)
- `name`, `country_code`, `city`
- `destination_id` FK → Destination (SET NULL)
- `is_active` BOOL

### `destinations_airline`
Maps to TA-002 `FlightSegment.carrier`.
- `id` UUID PK
- `iata` UNIQUE (2 chars), `icao` (3 chars)
- `name`, `country_code`, `is_active`

### `hotels_hotel`
Maps to TA-002 `HotelOffer` (name, hotel_class → `star_rating`, amenities, rating, description_short, image_urls).
- `id` UUID PK
- `catalog_ref` UNIQUE — surfaced as `Location.catalog_ref` on offers
- `name`, `destination_id` FK → Destination (PROTECT)
- `address`, `latitude`, `longitude`
- `star_rating` (1..5), `rating` (0..5)
- `brand`, `amenities` JSON, `description_short`, `image_urls` JSON
- `is_active`, `created_at`, `updated_at`
- Indexes: `(catalog_ref)`, `(destination_id, is_active)`, `(star_rating)`

### `hotels_room`
- `id` UUID PK
- `hotel_id` FK → Hotel (CASCADE)
- `room_type`, `capacity_adults`, `capacity_children`, `amenities` JSON, `is_active`
- Unique: `(hotel_id, room_type)`

### `mappings_providermapping`
Catalog-side index of external provider ids. Never surfaced via MCP except as `provider_meta.provider` + `provider_meta.provider_offer_id`.
- `id` UUID PK
- `provider`, `provider_entity_id`, `target_kind` (hotel|destination|airport|airline), `target_catalog_ref`
- `provider_attrs` JSON (internal-only)
- `is_active`, `last_seen_at`, `created_at`, `updated_at`
- Unique: `(provider, provider_entity_id, target_kind)`

### `mappings_routemapping`
- `id` UUID PK
- `provider`, `origin_airport_iata`, `destination_airport_iata`
- `is_round_trip_supported`, `is_active`, `last_seen_at`
- Unique: `(provider, origin_airport_iata, destination_airport_iata)`

### `pricing_pricesnapshot`
Maps to TA-002 `CatalogOffer` / `Price` / `Freshness` / `ProviderMeta`.
- `id` UUID PK
- `offer_id` (matches `HotelOffer.offer_id`), `product` (`hotel` for now)
- `hotel_id` FK → Hotel (CASCADE, nullable for flight rows later)
- Price: `amount`, `currency` (ISO-4217), `price_per` (`total` | `per_person` | `per_night`), `is_indicative`
- Freshness: `source_kind` (`live` | `cache` | `static`), `source_timestamp` (= `captured_at`), `expires_at`, `loaded_at`
- ProviderMeta: `provider`, `provider_offer_id`, `raw_payload_ref` (INTERNAL-ONLY)
- `internal_cost_amount` (INTERNAL-ONLY)
- Indexes: `(hotel_id, currency, -loaded_at)`, `(provider, provider_offer_id)`, `(offer_id)`, `(expires_at)`

> **Hard rule:** `raw_payload_ref` and `internal_cost_amount` MUST NOT be returned via MCP. The hotels service builds offer payloads without them and the MCP dispatcher strips them defensively.

### `pricing_searchcache`
- `id` UUID PK
- `request_hash` UNIQUE — sha256 of the normalized request
- `product`, `locale`, `currency`
- `normalized_request` JSON, `normalized_response` JSON
- `expires_at`, `created_at`
- Indexes: `(product, expires_at)`

### `core_auditlogentry`
Cross-app audit trail. One row per MCP tool call + per admin action.
- `id` UUID PK
- `audit_id` (cross-service correlation id from TA-002 `mcp_tool_call.audit_id`)
- `source` (mcp_tool | admin | service), `event` (stable name)
- Correlation: `conversation_id`, `turn_id`, `tool_call_id`, `tool_name`, `tool_version`
- Principal: `principal_kind`, `principal_id`, `scopes` JSON
- `status`, `error_code`, `error_message`
- Timing: `started_at`, `completed_at`, `latency_ms`
- Payloads: `args` JSON, `result_summary` JSON, `metadata` JSON
- Indexes: `(audit_id)`, `(conversation_id, turn_id)`, `(tool_name, started_at)`, `(source, started_at)`

## Open items

- `RouteMapping` may grow to support hub-and-spoke once flight ingestion lands (TA-006).
- `Room`-level pricing not yet modeled; `PriceSnapshot` currently hangs off `Hotel` only.
- Vector / RAG storage is out of scope here (see ADR-0001 + TA-008).
- Provider raw payloads are referenced (`raw_payload_ref`) but stored elsewhere (S3, decided in TA-006).
