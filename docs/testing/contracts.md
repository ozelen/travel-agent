# Contract Testing Approach

This document picks the contract-testing direction for the three contract surfaces in the project and justifies the choice. Owner: TA-013. Substrate: TA-002 (shared schemas) and TA-007 (MCP tool surface).

## Contract Surfaces

| # | Surface | Producer | Consumer(s) | Contract artifact |
|---|---|---|---|---|
| 1 | Chat Widget ↔ Agent API REST + SSE | Agent API | Chat Widget | JSON Schema derived from Pydantic (TA-002), committed under `docs/contracts/json-schema/`. |
| 2 | Agent API ↔ Travel Catalog MCP tools | Travel Catalog (MCP server) | Agent API (MCP client) | MCP tool schemas (input + output), one per tool (TA-007). |
| 3 | Data Ingestion → Travel Catalog (catalog write) | Travel Catalog domain | Data Ingestion | Pydantic / Django model row shape with idempotency + freshness fields. |

## Direction: Schema-Snapshot + Two-Sided Fixture Tests

**We do not adopt Pact / pact-broker for this wave.** We adopt a lighter approach that fits a small team and a Python+TS split:

1. **Schema-snapshot tests** at both ends of every contract.
2. **Two-sided fixture tests**: a small set of canonical request/response payload fixtures that both producer and consumer compile/parse without error.
3. **One source of truth per contract** — the producer.

### Why not Pact

- Pact-broker adds infra and process overhead that a 4-service monorepo with one Python producer per contract doesn't need yet.
- Most of our contracts are **schema-shaped**, not interaction-flow-shaped. Pact's value is replaying interaction sequences; we don't have many.
- MCP tools already require strict JSON Schema for input/output — the contract is the schema. Snapshotting + cross-side validation is enough.
- Reassess at the point we have either (a) more than one consumer per contract, or (b) frequent provider-side breakage, or (c) a separate frontend repo.

### Why not pure OpenAPI codegen

- We will still **emit** OpenAPI for the Agent API REST surface (FastAPI gives this for free) and JSON Schema for events / MCP tools. Codegen on the TS side is optional but encouraged.
- The contract test does not depend on codegen — it depends on schema parity.

## How It Works Per Surface

### 1. Chat Widget ↔ Agent API

**Producer side (Agent API, Python, pytest):**
- `test:contract` exports the Pydantic JSON Schemas for every event in `ConversationEvent`, every REST request, every REST response.
- Snapshot is written to `docs/contracts/json-schema/agent-api/*.json` and committed.
- On each run, the test compares freshly generated schema to the committed snapshot. A diff fails the test.
- Backward-compatibility rules (additive fields OK; required-field additions or type changes fail) are enforced by a small schema-diff helper. Breaking changes require an intentional snapshot update + ADR note.

**Consumer side (Chat Widget, TS, vitest):**
- Imports the same committed JSON Schemas from `docs/contracts/json-schema/agent-api/`.
- For each fixture in `docs/contracts/fixtures/` (see [test-data](./test-data.md)):
  - Parses the fixture against the schema using `ajv` or equivalent — must pass.
  - Asserts that the widget's own type definitions (TS types) accept the fixture — compile-time and runtime check.
- Optionally: codegen TS types from JSON Schema; if codegen is enabled, schema drift breaks the TS build.

**Result:** schema drift fails on **both** sides independently. No broker required.

### 2. Agent API ↔ Travel Catalog MCP Tools

Per TA-007 candidate tools: `search_hotels`, `search_flights`, `retrieve_policy_context`, `retrieve_destination_context`, `get_offer_details`, `check_price_freshness`, `create_quote_request`, `handoff_to_human_agent`.

**Producer side (Travel Catalog, Python, pytest):**
- Every MCP tool has explicit input + output schemas (TA-007 acceptance criterion).
- `test:contract` exports each tool's `input_schema` and `output_schema` to `docs/contracts/mcp/{tool_name}.json` and snapshots them.
- Tool handler tests assert that real handler responses validate against `output_schema` for a canonical set of inputs (including degraded/empty/freshness-stale cases).
- Auth / rate-limit / audit metadata fields are part of the schema — their presence is contract.

**Consumer side (Agent API, Python, pytest):**
- Loads `docs/contracts/mcp/*.json`.
- For every tool call the Agent API can issue, asserts the constructed input validates against `input_schema`.
- The MCP client integration test uses a **fake MCP server** that serves the recorded canonical responses; Agent API parsing of those responses must succeed.

**Error-mapping contract:** error responses are part of the contract. The producer enumerates error codes (auth, freshness-stale, rate-limit, upstream-unavailable, validation, not-found). The consumer asserts it handles each enumerated code; an unknown code is treated as `upstream-unavailable` and logged. See [chatbot evaluation](./chatbot-evaluation.md#tool-use-correctness).

**Idempotency contract:** `create_quote_request` and any other mutating tool MUST accept and honor an idempotency key. Producer test: repeated call with same key yields same result and a single audit entry. Consumer test: Agent API always supplies an idempotency key.

### 3. Data Ingestion → Travel Catalog Write

- Catalog domain exposes a single write contract: `upsert_offer(normalized_row)`.
- Producer side (Travel Catalog) snapshots the row schema + freshness/source metadata fields.
- Consumer side (Data Ingestion) has fixture-driven tests: for each recorded provider response, the normalizer emits a row that validates against the snapshot.
- Idempotency key: the normalized row must carry a deterministic key derived from provider + provider-side ID + ingestion run; producer enforces uniqueness; consumer test asserts derivation is stable across runs.

## Where Contracts Live

```
docs/contracts/
  pydantic/                  # source-of-truth Pydantic models (TA-002)
  json-schema/               # generated, committed snapshots
    agent-api/
      events/
      rest/
  mcp/                       # generated, committed MCP tool schemas
    search_hotels.json
    search_flights.json
    ...
  fixtures/                  # canonical request/response payloads used by both sides
    events/
    mcp/
```

`docs/contracts/` is **not owned by TA-013** — it is the deliverable of TA-002 and TA-007. This testing strategy specifies how those artifacts get exercised.

## Versioning

- Schemas are versioned per TA-002's versioning convention (open question there). Snapshots include the version in the filename or wrapping object.
- Breaking changes require: bump version, keep old snapshot, add ADR entry, coordinate consumer updates. The test must fail loudly when an old version is still referenced by a consumer.

## Failure Modes Contract Tests Must Catch

| Failure | Caught by |
|---|---|
| Producer adds required field without notifying consumers | Producer snapshot diff fails; consumer schema-parse fails on old fixture. |
| Producer changes field type | Producer snapshot diff fails. |
| Consumer parses field that was renamed | Consumer schema-parse fails against current snapshot. |
| MCP tool returns undocumented error | Producer test catches missing error in enum. |
| Mutating tool ignores idempotency key | Producer idempotency test catches. |
| Consumer sends payload that violates input schema | Consumer-side input validation test catches. |

## Out Of Scope For This Wave

- Pact / pact-broker.
- Cross-repo contract publishing (everything is monorepo).
- Consumer-driven contract negotiation rituals.
- Schema registry (Confluent, Apicurio).

These can be revisited if the repo splits or the team grows.
