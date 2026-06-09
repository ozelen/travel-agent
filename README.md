# Travel Agent

Monorepo for the **Tour Agent / Travel Agent** project — a conversational travel assistant that guides customers through multi-turn trip planning, extracts structured trip intent, consults a travel catalog and agency knowledge base, and produces summaries for human or automated follow-up.

> Status: End-to-end demo working against real IRIX (June 2026). See
> [`docs/HANDOFF.md`](./docs/HANDOFF.md) for the current state, file map,
> known gotchas, and verification steps. Work items continue in the
> Obsidian knowledge base under `clients/Travel Zone/projects/Tour Agent/Work Items/`.

## Architecture Overview

Architecture baseline is defined in [ADR-0001 Architecture Baseline Candidate](../Library/Mobile%20Documents/iCloud~md~obsidian/Documents/kb/Knowledge%20Base/clients/Travel%20Zone/projects/Tour%20Agent/ADR/0001%20Architecture%20Baseline%20Candidate.md) (Obsidian).

The system is split into four service boundaries plus infrastructure:

| Service | Purpose | Stack (candidate) |
|---|---|---|
| [`chat-widget/`](./chat-widget/README.md) | Traveler-facing React widget. Streams assistant messages over SSE; uses REST for deterministic actions. Talks to Agent API only. | TypeScript, React, SSE, REST |
| [`agent-api/`](./agent-api/README.md) | Thin conversation orchestrator. LLM calls, short-lived memory, conversation persistence, token accounting, async conversation events. Calls Travel Catalog via internal MCP tools. | Python, FastAPI, LangGraph, Pydantic |
| [`travel-catalog/`](./travel-catalog/README.md) | Authoritative travel data service. Catalog authorization, provider-normalized hotels/flights, price cache, Django admin, internal MCP tool surface. | Python, Django, MCP |
| [`data-ingestion/`](./data-ingestion/README.md) | Provider extraction, normalization, idempotent loads, retries, freshness metadata. Writes into Travel Catalog. | Python, Celery, RabbitMQ |
| [`infra/`](./infra/README.md) | Infrastructure as code. Terraform on AWS ECS, RDS Postgres, ElastiCache Redis, RabbitMQ-compatible broker, S3, CloudWatch, Secrets Manager. | Terraform, AWS |

### Boundary Rules

- Chat Widget depends on Agent API only.
- Agent API never talks to Travel Catalog's database or its provider integrations directly — it goes through the Catalog MCP tool surface.
- Travel Catalog is the policy enforcement point for travel data exposed to Agent API.
- Data Ingestion writes to Travel Catalog through asynchronous workflows; it does not bypass catalog domain rules.
- Postgres / Redis / RabbitMQ may share physical infrastructure but each bounded context owns its own logical schema or namespace.

See [`docs/conventions.md`](./docs/conventions.md) for tooling proposals and [`CONTRIBUTING.md`](./CONTRIBUTING.md) for contribution rules.

## Repository Layout

```
travel-agent/
  agent-api/         # FastAPI + LangGraph conversation orchestrator
  chat-widget/       # React + SSE chat widget
  travel-catalog/    # Django catalog + MCP tool surface
  data-ingestion/    # Celery workers + scheduled jobs
  infra/             # Terraform (AWS ECS) — placeholder
  docs/
    conventions.md   # Lint/format/test tooling proposals
  CONTRIBUTING.md
  README.md
  .editorconfig
  .gitignore
```

## Local Commands

> All commands below are **placeholders**. Each service README will own its real commands once skeletons land (TA-003 / TA-004 / TA-005 / TA-006).

Per service, the following command surface is expected (see each service README):

| Command | Purpose |
|---|---|
| `run` | Start the service locally |
| `format` | Auto-format source |
| `lint` | Static checks |
| `test:unit` | Fast in-process tests |
| `test:integration` | Tests touching local infra (DB, broker, cache) |
| `test:contract` | Contract tests against shared schemas (TA-002) |
| `test:e2e` | End-to-end flows across services |
| `coverage` | Coverage report |

A workspace-level orchestrator (e.g. `make`, `task`, or an npm/poetry workspace) has **not** been chosen yet — see Open Questions in `docs/conventions.md`.

## Package Managers

- Python services (`agent-api`, `travel-catalog`, `data-ingestion`): **`uv`** (locked 2026-06-03 — see `docs/conventions.md`).
- TypeScript service (`chat-widget`): **pnpm** preferred for monorepo workspace behavior; **npm** acceptable if pnpm proves friction.
- Infra: Terraform CLI; module layout TBD.

No lockfiles or dependency installs are part of this foundation work item (TA-001).

## Knowledge Base Links

Authoritative project planning lives in the Obsidian vault under `clients/Travel Zone/projects/Tour Agent/`:

- `README.md` — project overview
- `ADR/0001 Architecture Baseline Candidate.md`
- `Work Items/` — TA-001 … TA-013
- `Agent Skills/` — project skills (e.g. S-001 Architecture Boundary Steward)
- `Requirements/`, `Quality Attributes/`, `Building Blocks/`

## License & Ownership

Internal project for Travel Zone (DZ Rahal). Ownership and licensing TBD.
