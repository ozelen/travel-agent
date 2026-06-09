# Open Questions — Test Strategy

Owner: TA-013. These are decisions deferred out of the strategy that need an explicit owner and answer before the relevant layer becomes a blocking gate.

Format: `Q-AREA-N — question (owner / decision needed by)`.

## Evaluation

### Q-EVAL-1 — Conversation-flow scoring: LLM-as-judge, human, or both?

Layers B (extraction) and parts of C (RAG groundedness) are deterministic. The **conversation flow quality** dimension (did the bot ask the right next thing? was the tone right? did it recover gracefully?) needs a scorer.

Options:
1. LLM-as-judge with a rubric prompt. Fast, cheap, but introduces a second LLM dependency and judge bias.
2. Human review per release. High signal, low frequency, expensive.
3. Hybrid: LLM-as-judge on every nightly; human spot-check weekly on N random + all regressions.

**Recommendation:** start with (3). Lock judge model and rubric prompt as part of the eval contract.
**Owner:** TA-012 lead jointly with TA-013.
**Decision needed by:** before first eval baseline.

### Q-EVAL-2 — Real-LLM eval: which provider, who pays, what budget?

Nightly `test:eval --live-llm` needs a real LLM call. ADR-0001 leaves the LLM provider open.

Sub-questions:
- Provider: Anthropic? OpenAI? Other?
- Account ownership: client or contractor?
- Daily budget ceiling and behavior on overrun (skip vs. fail).
- Whether real-LLM eval ever blocks merge (current proposal: never, only nightly alert).

**Owner:** Client + project lead.
**Decision needed by:** when first eval baseline is established.

### Q-EVAL-3 — Golden-dataset ownership and curation cadence

Who owns adding/retiring golden conversations? Who reviews changes that shift the baseline?

**Recommendation:** TA-012 owner curates; PR review by TA-013 + a domain expert (travel agency stakeholder) for material changes.
**Owner:** Project lead.
**Decision needed by:** before first 10 goldens land.

### Q-EVAL-4 — RAG retrieval targets (precision@5, recall@5, groundedness)

Initial targets in [chatbot evaluation](./chatbot-evaluation.md#layer-c--rag-evaluation) are proposals. Lock after the first full corpus is indexed and labeled.

**Owner:** TA-008 lead + TA-013.
**Decision needed by:** after TA-008 RAG corpus exists.

## CI

### Q-CI-1 — Workspace orchestrator: `make`, `task`, npm scripts, or per-service only?

Repo root README leaves this open. Affects whether `make test:unit` runs per-service across the monorepo or whether each service is invoked independently.

**Recommendation:** `make` for cross-service orchestration; per-service commands stay native (`uv run pytest`, `pnpm test:unit`). Keep `make` thin — it dispatches, does not own logic.
**Owner:** TA-001.
**Decision needed by:** when CI workflow is written.

### Q-CI-2 — CI provider

GitHub Actions is the default expectation (`ozelen/travel-agent`); not confirmed. Other candidates: Buildkite, CircleCI, GitLab CI (only if repo moves).

**Recommendation:** GitHub Actions.
**Owner:** Project lead.
**Decision needed by:** before any CI work item starts.

### Q-CI-3 — Coverage thresholds: lock the proposed numbers?

[ci-gates](./ci-gates.md#coverage-thresholds-initial-proposal) proposes 70–75% line, 60–65% branch per service. Numbers are starting points.

**Recommendation:** revisit after each service has two real implementation waves under it. Don't lock now.
**Owner:** TA-013 + per-service skeleton owners.
**Decision needed by:** post first full implementation pass.

### Q-CI-4 — Container runtime in CI: testcontainers, docker compose, or kind?

Integration and e2e need Postgres, Redis, RabbitMQ. testcontainers gives per-test isolation; `docker compose` is simpler and matches local dev (TA-009).

**Recommendation:** `docker compose` for e2e (parity with TA-009), testcontainers for service-local integration where isolation pays off.
**Owner:** TA-009 + per-service skeleton owners.
**Decision needed by:** when CI workflow is written.

### Q-CI-5 — Test sharding / parallelism

When `test:e2e` full run grows past 15 min, we'll need sharding. Not a problem today.

**Owner:** TA-013.
**Decision needed by:** when full e2e exceeds budget.

## Contracts

### Q-CONTRACT-1 — JSON Schema generation toolchain

Pydantic ships JSON Schema generation; the exact draft (2020-12 vs older) and how to wire it into `test:contract` is implementation detail.

**Owner:** TA-002.
**Decision needed by:** when TA-002 lands.

### Q-CONTRACT-2 — MCP tool versioning

When does a tool become `search_hotels_v2`? Strategy (deprecation window, parallel availability) is not defined.

**Owner:** TA-007.
**Decision needed by:** before first tool changes.

### Q-CONTRACT-3 — Schema diff helper: build or buy?

Backward-compat enforcement (additive OK; required-field add fails) needs a small differ. Off-the-shelf options exist but mostly target OpenAPI, not Pydantic-derived JSON Schema.

**Recommendation:** small in-repo helper, ~100 LOC, covers our rules. Revisit if it grows.
**Owner:** TA-013 + TA-002.
**Decision needed by:** when first contract test is written.

## Flake / Quality

### Q-FLAKE-1 — Flake budget number (currently 3 per service)

Pulled from gut. Revisit after first month of CI data.

**Owner:** TA-013.

### Q-FLAKE-2 — Retry policy for known-flaky network tests

Current policy: at most one retry for known-network e2e. Define what "known-network" means precisely.

**Owner:** TA-013.

## Test Data

### Q-DATA-1 — Provider recording rotation cadence

Quarterly proposed; depends on how often providers actually change shapes.

**Owner:** Data Ingestion skeleton owner (TA-006).

### Q-DATA-2 — RAG corpus license and storage location

Agency knowledge base provenance and what we can commit needs an explicit answer.

**Owner:** Project lead + TA-008.

### Q-DATA-3 — Synthetic persona language coverage

Initial proposal: en + ar. Final list depends on launch languages (already open in TA-012).

**Owner:** TA-012.

## General

### Q-GEN-1 — When does each eval / e2e gate flip from non-blocking to blocking?

Strategy proposes nightly-only initially. Need explicit graduation criteria (e.g., "blocking once 4 weeks of green nightly with no false positives").

**Owner:** TA-013.
**Decision needed by:** when nightly eval baseline is stable.
