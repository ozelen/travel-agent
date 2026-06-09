# Conventions (Proposed)

This document records the **proposed** tooling and conventions for the Travel Agent monorepo. Nothing here is installed yet — these are defaults the service skeleton work items (TA-003 / TA-004 / TA-005 / TA-006) should confirm or replace, with a one-line note in their PR if they diverge.

## Editor

- `.editorconfig` at the repo root sets indent style (2 spaces, 4 for Python), LF line endings, and UTF-8.
- All editors should respect it. No additional editor config (`.vscode/settings.json`, etc.) is committed.

## Python (`agent-api`, `travel-catalog`, `data-ingestion`)

| Concern | Proposed tool | Rationale |
|---|---|---|
| Format | **`ruff format`** | Drop-in for Black, much faster, single tool for format + lint. `black` is an acceptable fallback if a service has a strong reason. |
| Lint | **`ruff check`** | One tool covers Flake8, isort, pyupgrade, many bug-bear rules. |
| Type check | **`mypy`** (strict per package, relaxed at boundaries) | LangGraph and Django typing maturity will dictate strictness per service. `pyright` is an acceptable alternative. |
| Tests | **`pytest`** with `pytest-asyncio` | Plus `pytest-cov` for coverage. Detailed strategy lives under `docs/testing/` (TA-013). |
| Package manager | **`uv`** (locked, 2026-06-03) | Decision: every Python service uses `uv` for env + dependency management. Service skeletons (TA-003/004/006) MUST use `uv` — no per-service variation. |
| Python version | **3.12+** | Standardized across services. |

### Suggested `pyproject.toml` ruff config (per Python service)

```toml
[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP", "SIM", "PL", "RUF"]

[tool.ruff.format]
quote-style = "double"
```

## TypeScript (`chat-widget`)

| Concern | Proposed tool | Rationale |
|---|---|---|
| Format | **`prettier`** | De-facto standard. |
| Lint | **`eslint`** with `typescript-eslint`, `eslint-plugin-react`, `eslint-plugin-react-hooks` | Standard React + TS setup. |
| Type check | **`tsc --noEmit`** in lint pipeline | Strict mode on. |
| Tests | **`vitest`** + React Testing Library; **`playwright`** for e2e | Vitest aligns with Vite; Playwright covers e2e/contract surface. |
| Package manager | **`pnpm`** preferred | Workspace support is cleaner if we ever add other TS packages; small disk footprint. `npm` is acceptable if pnpm causes friction. |
| Build tool | **Vite** | Fast dev server, good SSE story, simple config. |
| Node version | **20 LTS+** | Pin via `.nvmrc` or `package.json` `engines` field in TA-005. |

## Terraform (`infra/`)

- `terraform fmt -recursive` for format.
- `tflint` for lint with the AWS ruleset.
- `terraform validate` per environment.
- Module layout proposal lives in [`infra/README.md`](../infra/README.md).

## Cross-Cutting

- **Commit style**: Conventional Commits, scoped by service. See [`CONTRIBUTING.md`](../CONTRIBUTING.md).
- **Branch naming**: `<type>/<work-item-id>-<short-slug>`. See [`CONTRIBUTING.md`](../CONTRIBUTING.md).
- **Pre-commit**: a root `pre-commit` config is **not** included in TA-001; it should be added when the first skeleton lands so hook versions are pinned alongside the dependency that introduces them.
- **CI**: provider not yet chosen (GitHub Actions is the obvious default given `ozelen/travel-agent` is hosted on GitHub). The first CI workflow should run per-service `lint` and `test:unit`.

## Open Questions (foundation-level)

1. **Monorepo orchestrator.** Do we want a workspace-level runner (`make`, `task`, `nx`, `turborepo`) or are per-service Make/pnpm scripts enough? Recommendation: start with per-service scripts; add an orchestrator only if friction shows up.
2. **Pre-commit hook framework.** `pre-commit` (Python) is the obvious choice but commits us to a Python toolchain at the root. Husky + lint-staged is an alternative scoped per-package.
3. **CI provider.** GitHub Actions is the implicit default; confirm before TA-013 lands.
4. **Lockfile policy across the monorepo.** Each service commits its own `uv.lock` (Python) or `pnpm-lock.yaml` (TS); no root lockfile is currently planned.

These should be revisited when TA-009 (local dev environment) and TA-013 (test strategy) land.
