# CI Gates, Coverage Thresholds, Flake Policy

Owner: TA-013. CI provider not yet chosen — see [open questions](./open-questions.md) `Q-CI-2`.

This document is **policy**, not configuration. The actual `.github/workflows/` (or equivalent) lives in TA-001 / a future TA-CI work item; it must implement what is described here.

## Gate Tiers

Three tiers. A change must clear all blocking gates of every service it touches.

### Tier 1 — Blocking on every PR (per affected service)

| Gate | Tool | Must pass |
|---|---|---|
| Lint | ruff / mypy / eslint / tsc | yes |
| Format check | ruff format / prettier | yes |
| Type check | mypy / tsc | yes |
| `test:unit` | service-native | yes |
| `test:contract` | service-native | yes |
| Coverage threshold (unit-only) | coverage report | yes (see [thresholds](#coverage-thresholds-initial-proposal)) |
| Secret scan | gitleaks or equivalent | yes |

### Tier 2 — Blocking on every PR (workspace-wide smoke)

| Gate | What |
|---|---|
| `test:e2e` smoke | A 3-scenario subset of e2e: happy-path, invalid-input recovery, provider-unavailable fallback. Mocked LLM, no external network. Time budget < 5 min. |
| Contract drift check | Asserts `docs/contracts/json-schema/` and `docs/contracts/mcp/` are in sync with sources. |

The smoke subset is the **regression net**. It is intentionally small.

### Tier 3 — Nightly (non-blocking initially)

| Gate | What |
|---|---|
| `test:integration` full | All services, real local infra in CI containers. |
| `test:e2e` full | All required scenarios from [README](./README.md#required-e2e-scenarios). |
| `test:eval` | Full evaluation pack with replayed-recorded LLM. |
| `test:eval --live-llm` | Same eval pack against real LLM (budget-guarded). |
| Coverage trend report | Aggregated, posted to PR comments on next-day basis. |
| Dependency audit | pip-audit / npm audit / cargo audit. |
| Container build | Build (don't push) production images. |

Nightly failures open an issue, do not block merges.

### Tier 4 — On demand

| Gate | What |
|---|---|
| `test:live` | Smoke against live providers in a sandbox account. Manual trigger only. |
| Load smoke | k6 / locust ping at low RPS to confirm the local stack survives. |

## Coverage Thresholds (Initial Proposal)

Coverage measured on **unit + integration** combined, per service. Initial proposals — not locked. Bump after each service has had two real implementation waves. See [open questions](./open-questions.md) `Q-COV-1`.

| Service | Line coverage (initial) | Branch coverage (initial) | Rationale |
|---|---|---|---|
| agent-api | 75% | 65% | High logic density; LangGraph nodes, validators, token math. |
| travel-catalog | 70% | 60% | Django ORM dilutes meaningful coverage; focus on domain + MCP handlers. |
| data-ingestion | 75% | 65% | Idempotency / retry / DLQ logic is high-value, easy to test. |
| chat-widget | 70% | 60% | UI components contribute large surface with lower per-line value. |

Rules:

- Thresholds apply to the merged main branch. PRs that drop coverage by more than 1pp on any service get a warning; > 3pp blocks.
- New code in a PR (patch coverage) should be ≥ 80%; lower is reviewable but requires reviewer ack.
- Generated code (Django migrations, schema-generated TS, etc.) is excluded.
- A test that exists only to inflate coverage is a code smell; reviewers should call it out.

## Evaluation Gates

`test:eval` results are recorded as a trend. Regression rules:

| Metric | PR blocker? | Nightly alert? |
|---|---|---|
| Critical-field extraction F1 | Drop > 0.05 vs baseline = block | Drop > 0.02 = alert |
| Tool-use correctness | Any required tool call missed = block | — |
| Refusal correctness | Any new failure = block | — |
| Groundedness | Drop > 0.05 = block | Drop > 0.02 = alert |
| Token budget violations | Any new violation in a previously-passing conversation = block | — |
| Conversation flow score (LLM-as-judge, see open Q) | Drop > 0.1 = block once score is stable | Drop > 0.05 = alert |

Evaluation gates are **off** until the first full eval run produces a baseline. Until then, eval runs are informational.

## Flake Policy

A flake is any test that produces different results across runs on identical code.

### Rules

1. **No retry-to-green by default.** A failing test is failing. Test runners may retry **at most once** for known-network e2e tests; otherwise no retries.
2. **Quarantine, don't ignore.** A confirmed flake is moved to a `@quarantine` marker that runs out-of-CI-gating but still reports. Quarantining requires an open issue with the test name and a hypothesis.
3. **Time to fix or kill.** A quarantined test must be fixed or deleted within 10 working days. Stale quarantines block the nightly green badge.
4. **Flake budget.** No more than 3 quarantined tests per service at any time. Exceeding it blocks new test additions for that service until the budget is back under.
5. **Root-cause every flake.** Common causes — timing, ordering, shared state, real network. Each fix should add a regression guard (e.g., explicit await, fixture isolation, fake clock).
6. **No sleeps for synchronization.** Use polling-with-deadline or event hooks. A `sleep(n)` in a test fails review.
7. **Deterministic clocks and randomness.** Tests pin time and seed RNG; LangGraph node tests pin the LLM client's output.

### Detection

- Nightly job re-runs the full integration + e2e suites 3× and reports any test that differs.
- Coverage trend report flags newly-quarantined tests.

## Required CI Artifacts Per Run

| Artifact | When | Why |
|---|---|---|
| Per-service `coverage/` directory | every PR | trend + threshold gate |
| `test:e2e` video / trace (Playwright) on failure | every PR | debugging |
| Eval report JSON + markdown | nightly + on demand | trend + baseline diff |
| Contract snapshot diff | every PR | drift visibility |
| Quarantined-tests list | nightly | flake-budget tracking |

## CI Provider — Open

GitHub Actions is the default expectation given `ozelen/travel-agent`; not yet confirmed. See [open questions](./open-questions.md) `Q-CI-2`.

## Local-vs-CI Parity

- Every CI command must be runnable locally with the same invocation (`make test:unit`, `pnpm test:e2e`, etc.).
- CI provides the matrix (per-service, per-Python-version, per-Node-version), not unique commands.
- Local dev (TA-009) is the substrate for `test:integration` and `test:e2e` — same `docker compose` stack.
