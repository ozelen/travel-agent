# Provider Adapter Contract (TA-006)

A provider adapter plugs a third-party catalog source into the ingestion
pipeline. The contract is intentionally small so adapters stay focused on
"fetch + translate" and never participate in scheduling, retries, DB
writes, or freshness policy directly.

## Protocol

```python
class ProviderAdapter(Protocol):
    name: str

    def authenticate(self) -> None: ...

    # Reference data (stable global keys: iso:* / lang:*).
    def fetch_countries(self) -> Iterable[NormalizedCountry]: ...
    def fetch_nationalities(self) -> Iterable[NormalizedNationality]: ...
    def fetch_languages(self) -> Iterable[NormalizedLanguage]: ...

    # Geo (provider-scoped keys: <provider>:city:* etc.).
    def fetch_cities(self) -> Iterable[NormalizedCity]: ...
    def fetch_locations(self) -> Iterable[NormalizedLocation]: ...
    def fetch_regions(self) -> Iterable[NormalizedRegion]: ...

    # Transport / hotels.
    def fetch_airlines(self) -> Iterable[NormalizedAirline]: ...
    def fetch_hotels(self) -> Iterable[NormalizedHotel]: ...
```

Adapters register themselves via `ingest.providers.register_provider(...)`
on import; tasks resolve them by `name` so the beat schedule can pass
`provider_name` as a JSON-friendly Celery argument.

## Natural-key conventions

| Concern               | Natural key shape                      | Why                                                       |
|-----------------------|----------------------------------------|-----------------------------------------------------------|
| countries             | `iso:<ISO 3166-1 alpha-2>`             | Globally stable; deduped across providers automatically.  |
| nationalities         | `iso:<ISO 3166-1 alpha-2>`             | Same — nationality ISO is a stable global key.            |
| languages             | `lang:<IETF tag>`                      | `en_GB`, `ar_SA`, etc.                                    |
| airlines              | `iata:<IATA 2-char>`                   | Globally unique IATA code.                                |
| cities, locations, regions, hotels | `<provider>:<concern>:<provider_id>` | No global IATA-equivalent; provider id is the de facto key. |

## FK ordering

Cross-references travel as `*_natural_key` fields on the normalized
models. Loaders MUST run in dependency order so the FK targets exist
when the child rows arrive:

```
countries  →  nationalities  →  languages
   ↓
cities                                 (city.country_natural_key)
   ↓
locations  →  regions                  (location.city_natural_key)
   ↓
airlines                               (no FK)
   ↓
hotels                                 (hotel.country_natural_key + city_natural_key)
```

The beat schedule (`schedules.py`) sequences these by wall-clock offset
inside the same daily window so a fresh sync always converges.

## Required behaviours

| Concern                | Rule                                                                                       |
|------------------------|--------------------------------------------------------------------------------------------|
| Provider shape leakage | Provider-shaped fields MUST stay inside the adapter package.                               |
| Pagination             | `fetch_*` MUST yield records lazily — callers stream into the loader.                      |
| Idempotency            | Re-running a `fetch_*` MUST produce records with stable `natural_key` values.              |
| Authentication         | `authenticate()` MUST be idempotent and cheap on success (cache tokens internally).        |
| Freshness              | Every yielded record MUST carry a `freshness` payload via `ingest.freshness.stamp(...)`.   |
| Errors                 | Transient errors raise so the task runner retries; permanent errors raise typed exceptions. |
| Partial failures       | One bad item MUST NOT abort the rest of the stream — skip + log, never silently drop a batch. |

## Retry semantics (task runner)

- Exponential backoff: `min(60 * 2**retries, 600)` seconds.
- `INGEST_TASK_MAX_RETRIES` (default 5) before the failure routes to the
  dead-letter handler.
- Each adapter is responsible for HTTP-layer retries on individual
  requests (e.g. IRIX uses `tenacity` against 429/5xx with `Retry-After`
  awareness) so the Celery-level retry handles run-wide failures only.

## Partial-failure rules

- Stream-level (one bad record): adapters MUST skip and log with
  `record_kind` + `provider_id`. The loader still upserts the rest.
- Endpoint-level (entire concern fails): the task retries; on max
  retries the DLQ row records `concern` + `error`.
- Catalog-level (DB write fails mid-batch): the transactional upsert
  rolls back the failed batch; the task retries the whole concern. We
  prefer correctness over write-throughput at this stage.

## Open questions

See the README for the current list, including:

- Per-hotel detail fan-out (`/hotels/{id}/details`, `/images`,
  `/descriptions`) — per-hotel HTTP vs. Archive bulk export.
- Archive endpoint integration for weekly full rebuilds
  (`read:mapping-archive`).
- When `FAKE_IRIX_CLIENT_ID`/`SECRET` enforcement should tighten beyond
  "any bearer accepted".
- Per-concern `expires_at` defaults — should reference data carry a
  longer TTL than the master-list concerns?
