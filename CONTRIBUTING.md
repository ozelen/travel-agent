# Contributing

This document captures the conventions for working in the Travel Agent monorepo. Conventions are **proposals** until the relevant skeletons (TA-003 / TA-004 / TA-005 / TA-006) confirm them.

## Boundary Rules (non-negotiable)

These are enforced by review — see ADR-0001 and the **S-001 Architecture Boundary Steward** project skill.

1. **Chat Widget** depends only on Agent API.
2. **Agent API** must not access Travel Catalog's database or provider integrations directly. It calls the Catalog **MCP tool surface** for search, retrieval, price freshness, quote, and handoff.
3. **Travel Catalog** is the authoritative store for travel data and the policy enforcement point.
4. **Data Ingestion** writes to Travel Catalog through async workflows; it does not bypass Catalog domain rules.
5. Shared infra (Postgres, Redis, RabbitMQ) is physical reuse only — each bounded context owns its own logical schema or namespace.
6. Cross-service calls require a documented contract (see `docs/contracts/`, owned by TA-002).

## Contract-First Rule

Any cross-service interaction (HTTP, SSE, MCP tool, message on a queue) must have its contract checked in **before** either side starts implementing it. Contracts live under `docs/contracts/` (TA-002 deliverable). Do not add a runtime caller for a contract that does not exist there.

## Branch Naming

Proposed convention (final form TBD when CI lands):

```
<type>/<work-item-id>-<short-slug>
```

Examples:

- `feat/TA-003-agent-api-skeleton`
- `chore/TA-001-repo-foundation`
- `fix/TA-007-mcp-auth-timeout`
- `docs/TA-002-trip-intent-schema`

Types: `feat`, `fix`, `chore`, `docs`, `refactor`, `test`, `infra`.

## Commit Style

Conventional Commits, scoped by service when relevant:

```
<type>(<scope>): <subject>
```

Examples:

- `feat(agent-api): add LangGraph extraction node`
- `chore(repo): add monorepo gitignore`
- `docs(adr): record MCP auth decision`
- `fix(travel-catalog): correct price-cache TTL`

Scopes: `agent-api`, `chat-widget`, `travel-catalog`, `data-ingestion`, `infra`, `repo`, `adr`, `contracts`.

Subjects: imperative mood, lower-case, no trailing period, ≤ 72 chars.

## Pull Requests

- One work item per PR where possible. Reference the work item ID (e.g. `TA-003`) in the title.
- PR description should answer: **what changed**, **why**, **what was validated**, **what's still open**.
- Touching a boundary (new cross-service call, new contract, new shared dep) requires explicit call-out of which ADR or contract entry covers it. If none does, propose one in the same PR or block on it.
- Do not introduce new top-level folders without updating root `README.md` and (if architecturally meaningful) an ADR.

## Code Style

See [`docs/conventions.md`](./docs/conventions.md) for proposed tooling per stack. Until skeletons confirm these, treat them as defaults:

- **Python**: `ruff` for lint, `ruff format` (or `black`) for format, `mypy` for type checking, `pytest` for tests.
- **TypeScript**: `eslint` for lint, `prettier` for format, `tsc --noEmit` for type checking, `vitest` (or `jest`) for tests.
- **Terraform**: `terraform fmt`, `tflint`, `terraform validate`.

## Tests

Each service is expected to ship the following test categories (placeholder commands in each service README):

- `test:unit` — fast, in-process, no external infra.
- `test:integration` — touches local infra (DB, broker, cache) via docker-compose or testcontainers.
- `test:contract` — verifies the service still matches its shared contract (TA-002).
- `test:e2e` — flows that cross service boundaries.
- `coverage` — coverage report for unit + integration.

Detailed test strategy lives under `docs/testing/` (owned by TA-013) — do not pre-empt it here.

## Secrets

- Never commit real credentials, API keys, tokens, or provider secrets.
- `.env` files are git-ignored; only `.env.example` (placeholders) may be committed.
- Production secrets will be sourced from AWS Secrets Manager (per ADR-0001).

## Architecture Decisions

Material architecture changes require an ADR in the Obsidian knowledge base (`clients/Travel Zone/projects/Tour Agent/ADR/`). Reference the ADR ID in the PR.
