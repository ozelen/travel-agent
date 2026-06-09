# Agent API

Thin FastAPI conversation orchestrator for Tour Agent.

> Status: Skeleton landed in **TA-003**. Conversation flow, LLM prompts,
> and memory implementations land in TA-015 (prompts) and TA-016
> (memory). Catalog MCP tool schemas land in TA-007.

## What this service owns

Per [ADR-0001](../README.md), Agent API is intentionally thin. It owns:

- Chat boundaries (REST + SSE) for the Chat Widget.
- Conversation orchestration via **LangGraph** — extraction, validation,
  retrieval, catalog search, clarification, handoff nodes. State shape
  in [`docs/state.md`](docs/state.md).
- LLM calls (provider-agnostic interface in `agent_api.llm`).
- Short-lived session state in Redis (idempotency keys, SSE
  coordination, recent-turn window).
- Durable conversation persistence in Postgres logical DB `agent_db`
  (schema in [`docs/db-schema.md`](docs/db-schema.md)).
- Per-LLM-call token accounting (`llm_usage_event` ledger).
- Auditable MCP tool calls (`mcp_call_event`).

## Hard boundaries

- Does **not** access Travel Catalog's database directly.
- Does **not** call travel data providers directly.
- All catalog operations go through the Travel Catalog MCP tool surface
  (TA-007). The mock client in `agent_api.mcp.mock` is the only impl
  shipped with the skeleton.
- Does **not** connect to a live LLM in this skeleton —
  `AGENT_API_LLM_PROVIDER=mock` is the default.

## Stack

- Python 3.12+
- FastAPI + uvicorn
- LangGraph + langchain-core
- Pydantic v2 + pydantic-settings
- SQLAlchemy 2 + Alembic + psycopg (async)
- Redis (short-lived state)
- structlog + OpenTelemetry SDK
- Package manager: **`uv`** (locked — see `../docs/conventions.md`)

## Run locally

```bash
# from agent-api/
uv sync                         # creates .venv + installs deps
uv run uvicorn agent_api.app:app --reload --port 8000

# Smoke test
curl -s http://127.0.0.1:8000/healthz | jq .
curl -s http://127.0.0.1:8000/readyz  | jq .
```

The service binds to `0.0.0.0:8000` inside Docker and `127.0.0.1:8000`
during `--reload`. The Dockerfile is multi-stage and uv-based.

## Commands

| Command | What it does |
|---|---|
| `uv sync` | Resolve + install dependencies into `.venv` |
| `uv lock` | Regenerate `uv.lock` (commit the result) |
| `uv run uvicorn agent_api.app:app --reload` | Start the service in dev mode |
| `uv run ruff format .` | Format |
| `uv run ruff check .` | Lint |
| `uv run mypy src` | Type-check (strict at boundaries) |
| `uv run pytest -q` | All tests |
| `uv run pytest tests/unit -q` | Unit tests only |
| `uv run pytest tests/contract -q` | Contract tests (validate against TA-002 JSON Schemas) |
| `uv run alembic upgrade head` | Apply migrations (needs Postgres) |
| `uv run alembic downgrade base` | Roll back to empty |

## Environment

Copy `.env.example` to `.env` and adjust. The complete list of vars is
documented in `.env.example`; required ones:

| Var | Default | Purpose |
|---|---|---|
| `AGENT_API_DATABASE_URL` | `postgresql+psycopg://app:app@postgres:5432/agent_db` | Logical DB on shared instance |
| `AGENT_API_REDIS_URL` | `redis://redis:6379/0` | Short-lived state |
| `CATALOG_MCP_URL` | `http://travel-catalog:8001/mcp` | Catalog MCP endpoint |
| `AGENT_API_LLM_PROVIDER` | `mock` | `mock` \| `openai` \| `anthropic` |
| `AGENT_API_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |

## Module layout

```
agent-api/
  src/agent_api/
    app.py                    FastAPI factory + ASGI entrypoint
    config.py                 pydantic-settings (AGENT_API_*)
    api/
      health.py               /healthz, /readyz
      conversations.py        POST/GET /conversations
      messages.py             POST /conversations/{id}/messages
      sse.py                  GET  /conversations/{id}/stream
    graph/
      state.py                LangGraph ConversationState (TypedDict)
      nodes.py                node stubs (intent_extract, retrieve, ...)
    llm/
      interface.py            LLMClient protocol + TokenUsageRecord
      mock.py                 MockLLMClient (default)
    mcp/
      interface.py            CatalogMcpClient protocol + audit record
      mock.py                 InMemoryMcpClient (default)
    memory/
      interface.py            SessionStore + SummaryCache (TA-016 owner)
    persistence/
      models.py               SQLAlchemy ORM for agent_db
    observability/
      logging.py              structlog wiring (TA-010 envelope)
      tracing.py              OpenTelemetry SDK wiring
  migrations/
    env.py                    Alembic env
    versions/0001_initial.py  Baseline schema
  tests/
    unit/                     no I/O
    integration/              requires Postgres / Redis
    contract/                 validate against ../docs/contracts JSON Schemas
    e2e/                      full flow (mocked stack)
  docs/
    state.md                  LangGraph state shape
    db-schema.md              agent_db schema reference
  Dockerfile                  multi-stage uv build
  pyproject.toml              FastAPI + LangGraph + SQLAlchemy + uv
  alembic.ini
  .env.example
```

## Health endpoints

- `GET /healthz` — no dependencies; returns service, version, env,
  timestamp. Safe for liveness probes.
- `GET /readyz` — checks Postgres, Redis, Catalog MCP. Returns
  per-component status. Probes are stubbed pending TA-009 wiring; the
  endpoint shape is stable.

## What's intentionally NOT here

- Final LLM prompts (TA-015).
- Memory implementations / Redis layout (TA-016).
- Live MCP client (TA-007 publishes the tool schemas).
- `docker-compose.yml` wiring (TA-009).
- Cost dashboards / alert rules (TA-010 follow-ups).
- Test fixtures / golden examples (TA-013).

## Related work items

- **TA-002** Shared Contracts And Schemas — source-of-truth for wire shapes.
- **TA-007** Catalog MCP Tool Surface — Agent API is the consumer.
- **TA-009** Local Dev Environment — owns `docker-compose.yml`.
- **TA-010** Observability And Token Controls — logging / tracing / cost.
- **TA-013** Test Strategy And Coverage — extends `tests/` here.
- **TA-015** Prompt Engineering — fills in `graph/nodes.py`.
- **TA-016** Memory & Profile Sync — fills in `memory/` and the snapshot table.
