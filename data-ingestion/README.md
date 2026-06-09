# Data Ingestion

Provider extraction, normalization, and catalog-load workers for Tour
Agent. Skeleton from TA-006 with the first concrete adapter (IRIX) from
TA-014.

> Status: skeleton + IRIX adapter wired against a local fake server. Real
> IRIX credentials flow via environment only. See open questions below.

## What lives here

- `src/ingest/` — Celery app, normalize models, loaders, tasks, and the
  IRIX adapter package.
- `docs/adapter-contract.md` — the provider adapter protocol.
- `docs/failure-modes.md` — per-endpoint × failure-type policy matrix.
- `tests/{unit,integration,contract,e2e}/` — coverage that backs the
  adapter contract and the IRIX normalize layer.

## Stack

- Python 3.12+, `uv` for dependency + venv management.
- Celery 5.x (worker + beat), Kombu for queue topology, RabbitMQ broker,
  Redis result backend.
- httpx + tenacity for outbound HTTP.
- pydantic v2 for both IRIX-shaped + normalized models.
- SQLAlchemy 2.x (load path only) + psycopg.
- structlog + OTel SDK (no-op exporter; TA-010 wires the real one).

## Layout

```
data-ingestion/
  Dockerfile                # multi-stage, runs the worker by default
  pyproject.toml + uv.lock  # uv-managed
  .env.example              # all INGEST_* + IRIX_* variables
  docs/
    adapter-contract.md
    failure-modes.md
  src/ingest/
    app.py                  # Celery factory + queue topology
    settings.py             # pydantic-settings
    schedules.py            # Celery beat
    freshness.py            # source / source_timestamp / loaded_at / expires_at
    dead_letter.py          # DLQ handler -> ingest_failures table
    observability/          # structlog + OTel stubs
    normalize/              # normalized models that cross into loaders
    loaders/                # SQLAlchemy upserters (catalog DB writes)
    providers/
      __init__.py           # ProviderAdapter protocol + registry
      irix/                 # IRIX adapter (client + endpoints + normalize)
    tasks/                  # provider-agnostic Celery tasks
  tests/
    unit/ integration/ contract/ e2e/
```

## Quickstart

Local dev assumes RabbitMQ, Postgres, Redis, and the `fake-irix` service
are up (TA-009 wires these in `infra/docker-compose.yml`).

```sh
# install deps
uv sync

# unit + contract tests
uv run pytest -q

# launch worker (broker + result backend required)
uv run celery -A ingest.app worker -l info

# launch beat (separate process)
uv run celery -A ingest.app beat -l info

# show registered tasks
uv run celery -A ingest.app inspect registered
```

The Dockerfile's default `CMD` runs the worker; the beat container in
compose reuses the same image with `command: ["celery", "-A",
"ingest.app", "beat", "-l", "info"]`. Healthcheck uses
`celery -A ingest.app inspect ping`.

## Why ingestion writes to `catalog_db` directly

Ingestion is the only non-catalog service that opens a SQLAlchemy
connection to the catalog database. Going through the catalog HTTP API
would force the read path to host long-running bulk writes — that
violates the "request path doesn't depend on long-running ingestion
jobs" boundary. Writes are confined to `ingest/loaders/` and use the
catalog's reference tables (`catalog_countries`, `catalog_nationalities`,
`catalog_languages`, `catalog_cities`, `catalog_locations`,
`catalog_regions`, `catalog_airlines`, `catalog_hotels`,
`ingest_failures`); Travel Catalog (TA-004) owns the schemas +
migrations.

## Configuration

All settings come from `INGEST_*` and `IRIX_*` env vars; see
`.env.example`. Real IRIX credentials live in Parameter Store / Secrets
Manager and are injected at runtime — never committed.

| Variable                            | Purpose                                          |
|-------------------------------------|--------------------------------------------------|
| `INGEST_BROKER_URL`                 | RabbitMQ AMQP URL.                               |
| `INGEST_RESULT_BACKEND`             | Redis URL for Celery results.                    |
| `INGEST_CATALOG_DATABASE_URL`       | SQLAlchemy URL for catalog DB writes.            |
| `INGEST_DEFAULT_FRESHNESS_TTL_SECONDS` | Default freshness window (24h).               |
| `INGEST_FAILURES_TABLE`             | Table that backs the DLQ handler.                |
| `IRIX_BASE_URL` / `IRIX_TOKEN_URL`  | Point at `fake-irix` locally, real IRIX in prod. |
| `IRIX_CLIENT_ID` / `IRIX_CLIENT_SECRET` / `IRIX_SCOPES` | OAuth2 client-credentials. |

## Beat schedule (defaults)

| Task                              | Cadence                        |
|-----------------------------------|--------------------------------|
| `sync_countries(irix)`            | weekly, Sun 01:00 UTC          |
| `sync_nationalities(irix)`        | weekly, Sun 01:10 UTC          |
| `sync_languages(irix)`            | weekly, Sun 01:20 UTC          |
| `sync_cities(irix)`               | daily, 02:00 UTC               |
| `sync_locations(irix)`            | daily, 02:30 UTC               |
| `sync_regions(irix)`              | daily, 02:40 UTC               |
| `sync_airlines(irix)`             | daily, 03:00 UTC               |
| `sync_hotels(irix)`               | every 6h at `:45`              |

`sync_prices` was removed: indicative pricing is no longer pre-ingested.
Live quotes come through the Catalog MCP tool surface (TA-007) which
calls the Hotels / Flights APIs at request time. Hotel details, images,
and descriptions are deferred to a follow-up ticket; the right shape
for the weekly full rebuild is the Mapping Archive endpoint
(`read:mapping-archive` scope).

## Failure handling

See `docs/failure-modes.md`. In short: HTTP layer retries 429/5xx with
`Retry-After` awareness; the task runner retries the concern with
exponential backoff; exhaustion routes a structured row to
`ingest_failures` via the DLQ handler.

## Open questions

1. **Mappings scope** — destinations + airports + airlines are obviously
   in scope; what about static currency tables, cabin/fare-brand
   dictionaries, baggage rules? Pending DZR confirmation.
2. **Real IRIX endpoint coverage** — fixture shapes mirror the
   `external-service-requests/*` patterns in DZR but we need a real-IRIX
   response sample per endpoint to lock the pydantic schemas.
3. **Schedule cadence** — defaults are educated guesses; we need the
   provider's expected refresh frequency + any rate-limit envelope.
4. **`ingest_failures` location** — does this table live in `catalog_db`
   (current default) or a dedicated `ingestion_db`? Current default
   keeps the failures alongside the data they failed to load; an
   ingestion-only DB would be cleaner if ingestion grows other state.
5. **Indicative prices** — fetching `is_indicative=True` prices now
   versus deferring until Travel Catalog defines the live-quote path.
   `IrixAdapter.fetch_indicative_prices` is a no-op pending that
   decision.

## Related work items

- TA-006 (this scaffold).
- TA-014 (IRIX adapter — this PR).
- TA-002 (catalog contracts the normalize layer mirrors).
- TA-004 (catalog migrations the loaders depend on).
- TA-009 (compose wiring for `fake-irix` + beat container).
- TA-010 (real observability exporters slot into `observability/`).
