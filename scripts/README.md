# Dev seed data

Static IRIX Mapping Archive exports (Countries, Cities, Locations as XML in
a single zip) — the offline alternative to paginating the live
`/mapping/v1/*` HTTP endpoints. Loading from a zip is bit-identical to the
HTTP path (same `provider="irix"`, same natural keys, same upserts) but
much faster and works without IRIX credentials, which makes it the right
default for dev + CI + integration tests.

## Files

- `data/mapping-data-24032026.zip` — archive from 2026-03-24, 7.3 MB,
  three XML members:
  - `Countries.xml` — ~250 rows
  - `Cities.xml` — ~50,000+ rows
  - `Locations.xml` — ~10,000+ rows (airports, train stations, bus stations, …)

## How to seed

From the project root, with the stack running (`make dev-up`):

```sh
make seed-archive
# or with a different archive:
make seed-archive ZIP=scripts/data/some-other.zip
```

This runs:

```sh
docker compose exec -T data-ingestion \
    python -m ingest.scripts.seed_from_archive /seed/mapping-data-24032026.zip
```

The `data-ingestion` container has `./scripts/data` mounted at `/seed`
(read-only). The seeder streams each XML (with `iterparse` — memory flat
regardless of size), normalizes through the same Pydantic models the HTTP
adapter uses, and upserts in batches of 1,000 via the same
`loaders.upsert.*` SQL. Re-running over an HTTP-synced DB is safe — ON
CONFLICT DO UPDATE.

## Why not Celery?

This is dev/test data; pushing through a broker would only add steps.
The seed module is a plain CLI under `data-ingestion/src/ingest/scripts/`,
runnable directly with `python -m`. The same module could later wrap a
Celery task for production archive refreshes (see TA-014 open question on
the Archive endpoint).
