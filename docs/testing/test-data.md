# Test Data Strategy

Owner: TA-013.

Rules for fixtures, factories, synthetic data, recorded provider responses, and PII handling across all test layers.

## Principles

1. **Synthetic by default.** No real customer data, no real provider responses copied verbatim from production, no real LLM transcripts from production conversations.
2. **Deterministic by default.** Tests pin time, RNG seed, and any external behavior.
3. **Fixtures are the contract surface.** A fixture used by a contract test is part of the contract — touching it requires the same care as touching a schema.
4. **One copy, many consumers.** Shared fixtures (events, MCP responses) live under `docs/contracts/fixtures/`; service-specific fixtures live in `<service>/tests/fixtures/`.
5. **Factories for breadth, fixtures for depth.** Factories (faker-style) generate broad coverage with random valid data; canonical fixtures provide hand-curated edge cases.

## Categories

### A. Schema Fixtures (contracts/)

Canonical payloads for each shared schema (TA-002) and each MCP tool (TA-007). Hand-written, committed.

Used by:
- Contract tests (both sides) — see [contracts](./contracts.md).
- Doc examples.

Constraints:
- Must validate against the current schema.
- Must cover: minimal valid, maximal valid, common case, edge case (multilingual user text, missing optional fields, freshness-stale, provider-degraded).
- One fixture per case per schema; no clever parameter sweeps in this directory.

### B. Domain Factories (per service)

Code-level factories (e.g., `factory_boy`, `polyfactory`, `@faker-js/faker`) that emit valid domain objects with randomized but constrained data.

Used by:
- Unit tests for breadth.
- Integration tests where many rows are needed.

Constraints:
- No hard-coded real names, emails, phone numbers, or addresses. Faker generators are fine.
- Deterministic seed for any test that asserts behavior (random seed only for property tests).
- Factories live in `<service>/tests/factories/`.

### C. Recorded Provider Responses

Travel data providers (catalog APIs) produce real JSON shapes. The Data Ingestion service must parse those shapes; the Catalog service must serve normalized versions of them.

Strategy:
- One **representative** recording per provider per resource type (hotel, flight, availability, price).
- Recordings are **scrubbed**: provider auth tokens, customer-identifying fields, and any PII removed; replaced with deterministic placeholders.
- Recordings live in `data-ingestion/tests/fixtures/providers/<provider>/<resource>.json` with a `RECORDING.md` per provider documenting scrubbing rules and source date.
- A second set of **adversarial** recordings: malformed JSON, missing required fields, unexpected enum values, degraded/empty responses. Hand-crafted from the representative shape.
- Recordings are **never** auto-refreshed from live providers by CI. Refresh is a manual, reviewed action with an ADR-style note when behavior changes.

### D. Recorded LLM Responses

For chatbot evaluation determinism, real LLM responses are captured once per golden conversation and replayed.

Strategy:
- Each golden conversation has a `replay/` sibling with per-turn recorded LLM responses.
- Replay is content-addressed by `(model, prompt_hash, tool_state_hash)` — change any of those and the recording must be regenerated.
- Regeneration is a manual action, reviewed, and produces a diff that surfaces in PR.
- A nightly `test:eval --live-llm` job optionally hits the real provider — see [chatbot evaluation](./chatbot-evaluation.md#llm-provider-in-eval).

### E. Knowledge-Base / RAG Corpus

Per TA-008, RAG operates over agency FAQs, destination content, and curated hotel/destination text.

Test strategy:
- A **frozen** evaluation corpus (committed) — never grows except by intentional update.
- A small set of labeled QA pairs (`travel-catalog/tests/eval/rag/`).
- Embeddings cached on disk; embedding-provider call gated by CI flag.
- Real production corpus is **not** committed.

### F. Synthetic Personas (golden conversations)

Personas drive golden conversations (TA-012). Each persona is a synthetic individual.

Schema:

```yaml
id: persona-budget-family-4
display_name: "Aisha"        # synthetic given name
language: en
home_country: AE
home_city: DXB
travelers:
  adults: 2
  children: 2
  child_ages: [6, 9]
budget:
  amount: 8000
  currency: AED
preferences:
  hotel_class_min: 3
  board: "half-board"
  near_beach: true
constraints:
  visa_required_for: ["GR", "ES"]
  accessibility: null
notes: "Travels in school holidays only."
```

Constraints:
- No real names. Synthetic given name + no surname.
- No real phone/email/address. If a flow requires contact, use `aisha@example.invalid`.
- Reused across golden conversations; behavior cues live in the conversation, not the persona.

## PII Rules

Strict, enforced by lint where possible.

1. **No real names** in any fixture, golden conversation, recording, or factory default.
2. **No real emails / phones / addresses.** Use reserved test domains (`example.com`, `example.invalid`), `555` US numbers or country-specific reserved ranges, and synthetic addresses.
3. **No real payment data.** Use only test card numbers from card-scheme test ranges; no expiry dates that resemble real account formats.
4. **No real passport / visa numbers.** Use obvious placeholders (`PASSPORT-TEST-001`).
5. **No real customer transcripts.** Even paraphrased — use only personas designed for testing.
6. **Provider recordings must be scrubbed** before commit; a recording without a `RECORDING.md` declaring scrubbing rules fails review.
7. **Audit logs in tests** that capture user input must redact or use synthetic input.

A pre-commit hook should grep for common PII patterns in `tests/` and `docs/contracts/fixtures/` (emails not at `example.*`, phone-shaped strings, passport-shaped strings) and fail on hits with an allowlist for known synthetic values.

## Time And Randomness

- Tests pin time using `freezegun` (Python) / `vi.setSystemTime` (vitest) / equivalent.
- RNG seeds are pinned (`random.seed`, `Math.seedrandom`, etc.).
- LangGraph node tests pin LLM client to a stub returning deterministic output.
- Real-time SSE tests use a virtual clock or explicit `await` on events, never `sleep`.

## Idempotency Keys

For tests that exercise idempotency (MCP `create_quote_request`, ingestion writes):

- The key derivation function is part of the contract — tested deterministically.
- Tests must call the same operation twice and assert idempotent behavior, not just call it once.

## Fixture Naming

```
docs/contracts/fixtures/
  events/
    conversation-event--text--minimal.json
    conversation-event--text--multilingual.json
    conversation-event--tool-call--search-hotels.json
  mcp/
    search-hotels--request--happy.json
    search-hotels--response--happy.json
    search-hotels--response--freshness-stale.json
    search-hotels--response--empty.json
```

Pattern: `<subject>--<aspect>--<variant>.json`. Variants follow a closed vocabulary (`minimal`, `maximal`, `happy`, `empty`, `degraded`, `freshness-stale`, `auth-denied`, `validation-error`, `multilingual`).

## Storage Of Large Fixtures

If any fixture exceeds 100 KB (likely for provider recordings or RAG embeddings), it goes through git LFS, or a `make fixtures` step downloads them from a controlled storage location. No raw binary blobs in the repo by default.

## Refresh / Rotation

| Asset | When refreshed | How |
|---|---|---|
| Schema fixtures | When schema changes | Hand-update; reviewed with schema change. |
| Domain factories | As needed | Code change; reviewed normally. |
| Provider recordings | Manually, when provider shape changes or once per quarter | Re-record from sandbox, re-scrub, commit with `RECORDING.md` diff. |
| LLM replays | When prompt/model changes | Re-record with `test:eval --regenerate` (gated). |
| RAG corpus | When agency knowledge changes | Manual update with ADR note if behavior shifts. |
| Personas | Rare; when scenarios change | Hand-edit. |

## Cross-References

- **TA-002** — owns the schemas the fixtures validate against.
- **TA-007** — owns the MCP tool schemas.
- **TA-008** — owns the RAG corpus and labeled QA set.
- **TA-011** — owns the authorization rules tests assert.
- **TA-012** — owns the personas and golden-conversation content.
