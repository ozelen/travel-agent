# Travel Catalog

Authoritative travel data + authorization boundary for Tour Agent.

Status: TA-004 skeleton (Django 5.x · Python 3.12+ · `uv`). MCP tool surface lands in TA-007.

Owns `catalog_db` (see [`docs/db-schema.md`](docs/db-schema.md)) and the `/mcp` tool surface. Provider-specific fields stay behind adapters — they are NEVER surfaced via MCP.

## Quick start

```bash
# 1. sync dependencies (creates .venv via uv)
uv sync

# 2. start Postgres + Redis (Wave 2 convention: 5432 / 6379)
#    e.g. via the root docker-compose.yml when TA-009 wires it.

# 3. apply migrations
uv run python manage.py migrate

# 4. run the dev server on port 8001
uv run python manage.py runserver 0.0.0.0:8001
```

Health checks:

```bash
curl http://localhost:8001/healthz
curl http://localhost:8001/readyz
```

MCP tool catalog:

```bash
curl http://localhost:8001/mcp/
```

## Env

Copy `.env.example` → `.env` and edit. All env vars use the `CATALOG_` prefix (Wave 2 convention). Required:

| Var | Notes |
|---|---|
| `CATALOG_DATABASE_URL` | `postgresql://app:app@postgres:5432/catalog_db` |
| `CATALOG_REDIS_URL` | `redis://redis:6379/1` |
| `CATALOG_SECRET_KEY` | `dev-only-not-real` for local; real value in prod |
| `CATALOG_DEBUG` | `1` for dev, `0` for prod |
| `CATALOG_ALLOWED_HOSTS` | `localhost,travel-catalog` |
| `CATALOG_AUTHZ_BACKEND` | `dev` (AlwaysAllow) · `deny` (DenyAll, tests) |

When `CATALOG_DATABASE_URL` is unset the dev settings fall back to a local SQLite file. This is purely a convenience for `manage.py check`; production-shape always uses Postgres.

## Layout

```
travel-catalog/
  Dockerfile                  # multi-stage uv build, gunicorn on 8001
  pyproject.toml + uv.lock
  manage.py
  .env.example
  README.md
  docs/
    db-schema.md              # catalog_db schema outline (this PR)
  src/travel_catalog/
    settings/{base,dev,prod}.py
    urls.py
    wsgi.py / asgi.py
    apps/
      core/                   # health, audit log, structured logging
      destinations/           # Destination, Airport, Airline
      hotels/                 # Hotel, Room (+ service-layer search)
      mappings/               # ProviderMapping, RouteMapping
      pricing/                # PriceSnapshot, SearchCache, freshness service
      mcp_tools/              # /mcp dispatcher + pydantic schemas + authz
  tests/
    unit/                     # health, authz denied path
    contract/                 # MCP shapes + TA-002 schema validation
    integration/
    e2e/
```

## MCP tool surface (skeleton)

Mounted at `/mcp` on port 8001. JSON over HTTP — choice of FastMCP vs raw HTTP is an open question on TA-004; the dispatcher in `mcp_tools/views.py` is deliberately thin so it can be replaced once the library decision is made.

| Tool | Scope | Notes |
|---|---|---|
| `catalog.search_hotels` | `catalog.read` | Returns `CatalogSearchResponse` (TA-002 catalog.v1). |
| `catalog.search_flights` | `catalog.read` | Stub — full impl arrives with TA-006 + TA-007. |
| `catalog.get_destination_details` | `catalog.read` | LLM-safe `Location` projection. |
| `catalog.check_price_freshness` | `catalog.read` | Returns freshness only — never internal cost / margin. |
| `catalog.create_quote_request` | `catalog.write_quote` | Stub — queues a quote request. |
| `catalog.handoff_to_human_agent` | `catalog.handoff` | Stub — queues a handoff. |

Each call:
- validates input + output via pydantic (`mcp_tools/schemas.py`),
- runs catalog-side authz (`mcp_tools/authz.py`; `AlwaysAllow` in dev, `DenyAll` test backend, token-scoped backend lands in TA-011),
- emits a `core.AuditLogEntry` row mirroring TA-002 `mcp_tool_call.v1` (and a structured log line),
- strips `provider_meta.raw_payload_ref` + internal cost fields from outputs (defense in depth).

## Tests

```bash
uv run pytest -q                                          # all tests
uv run pytest tests/unit -q                               # unit only
uv run pytest tests/contract -q                           # TA-002 schema checks
uv run python manage.py check
uv run python manage.py makemigrations --dry-run
```

Contract tests load `docs/contracts/json-schema/catalog.json` + `mcp_tool_call.json` from the monorepo root and validate fixtures + dispatcher responses against them. If TA-002 contracts move, update the path in `tests/conftest.py::contracts_dir`.

## Related work items

- **TA-002** Shared Contracts And Schemas — canonical JSON schemas + pydantic models we mirror.
- **TA-006** Data Ingestion Skeleton — writes PriceSnapshot via Catalog services.
- **TA-007** Catalog MCP Tool Surface — full implementation of every tool we stub here.
- **TA-009** Local Dev Compose — wires Postgres / Redis / RabbitMQ / services together.
- **TA-010 / TA-014** Observability — formalizes the structured log + OTel span we already emit on tool calls.
- **TA-011** Security And Authorization Model — replaces the `AlwaysAllow` backend with token-scoped + session-scoped authz.
