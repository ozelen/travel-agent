# Local Development

Single command to get going:

```sh
cp .env.example .env
make dev-up
make smoke
open http://localhost:5173
```

`make dev-up` builds every service image, brings the stack up, waits for all
healthchecks to pass, and runs the Django + Alembic migrations. `make smoke`
hits `/healthz` on every HTTP service from your host.

## What runs

| Service          | Host URL                       | Purpose                                                |
| ---------------- | ------------------------------ | ------------------------------------------------------ |
| chat-widget      | http://localhost:5173          | Traveler-facing React UI                               |
| agent-api        | http://localhost:8000          | FastAPI conversation orchestrator                      |
| travel-catalog   | http://localhost:8001          | Django catalog + MCP tool surface (`/mcp`)             |
| data-ingestion   | (no port)                      | Celery worker + beat                                   |
| fake-irix        | http://localhost:9090          | IRIX provider stand-in                                 |
| postgres         | localhost:5432                 | `agent_db`, `catalog_db` (user `app`/`app`)            |
| redis            | localhost:6379                 | db 0 agent / db 1 catalog / db 2 ingest                |
| rabbitmq         | localhost:5672, UI :15672      | Celery broker (`app`/`app`)                            |

## Common tasks

```sh
make dev-ps                   # show container status + health
make dev-logs                 # tail everything
make dev-restart svc=agent-api
make dev-shell  svc=travel-catalog
make migrate-agent            # Alembic head
make migrate-catalog          # Django migrate
make seed-ingest              # kick a one-shot IRIX sync
make dev-down                 # stop, keep volumes
make dev-clean                # stop + drop volumes (resets postgres init)
```

## Bring-up order

```
postgres + redis + rabbitmq   (infra, healthchecked)
        ↓
fake-irix                     (provider stand-in)
        ↓
travel-catalog + data-ingestion (worker + beat)
        ↓
agent-api
        ↓
chat-widget
```

This is encoded as `depends_on: { condition: service_healthy }` in
`docker-compose.yml`. If `make dev-up` returns success, every health gate has
passed.

## Optional overrides

Copy `docker-compose.override.example.yml` to `docker-compose.override.yml`
to opt in to:

- Hot-reload mounts (uvicorn `--reload`, Django `runserver`, Vite dev server).
- The observability stack (OpenTelemetry Collector + Prometheus + Grafana +
  Jaeger). Also set `OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318`
  in `.env`. The full design lives in [docs/observability/](observability/).
- Alternate host ports if 5432 / 6379 collide with a host-installed instance.

## Troubleshooting

- **Port conflict on 5432 / 6379 / 5673 / 8000 / 8001 / 5173 / 9090.** Either
  stop the host process or use the override file to remap host ports.
- **Postgres init didn't run.** The `init.sql` only runs against an empty
  data volume. If you changed it after first boot, run `make dev-clean` to
  drop the volume and bring the stack back up.
- **fake-irix state looks stale.** Its persistent volume is
  `tour-agent_fake-irix-data`. `make dev-clean` resets it; targeted reset is
  `docker volume rm tour-agent_fake-irix-data` while the stack is down.
- **Migrations failed during `dev-up`.** The compose file enforces health
  ordering, but migrations are run by the Makefile after `compose up --wait`
  returns. Re-run `make migrate-catalog` or `make migrate-agent` directly.
- **Celery worker not picking up tasks.** Confirm RabbitMQ is healthy
  (`make dev-ps`) and that `INGEST_BROKER_URL` points at the in-cluster name
  `rabbitmq`, not `localhost`.
- **LLM 401 / paid calls.** The default `AGENT_API_LLM_PROVIDER=mock` should
  prevent live calls. Check `.env` if you're seeing outbound LLM traffic.

## Boundaries this respects

Per ADR-0001 and S-001 (Architecture Boundary Steward):

- Agent API does NOT mount `catalog_db`. It only reads catalog data through
  `CATALOG_MCP_URL`.
- Data Ingestion writes to `catalog_db` directly because that is the
  ingestion contract; it does not call Travel Catalog over MCP for writes.
- Chat Widget depends only on Agent API.
- All cross-service URLs use container DNS names (`agent-api`,
  `travel-catalog`, `fake-irix`, …), not `localhost`.
