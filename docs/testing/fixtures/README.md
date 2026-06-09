# Evaluation Fixtures

> Status: First-cut fixtures for TA-013. These artifacts back the eval pack defined in [chatbot-evaluation.md](../chatbot-evaluation.md) and the required E2E scenarios in [README.md](../README.md#required-e2e-scenarios). They live here so the strategy doc has runnable evidence; once TA-003 lands an eval harness, the goldens and expecteds move to `agent-api/tests/eval/` (see [Long-term location](#long-term-location)).

Owner: TA-013. Consumers: TA-003 (agent-api eval harness), TA-012 (demo conversations), `test:eval` and `test:contract` in `per-service.md`.

## Layout

```
docs/testing/fixtures/
  README.md                                <- this file
  personas/                                <- CustomerProfile.v1 PII-free personas
    family-of-four.json
    solo-business.json
    couple-leisure.json
  golden/                                  <- one YAML per S-010 required scenario
    01-happy-path-trip-planning.yaml
    02-invalid-input-recovery.yaml
    03-catalog-lookup.yaml
    04-rag-answer.yaml
    05-provider-unavailable-fallback.yaml
    06-urgent-handoff.yaml
  expected/                                <- per-scenario terminal snapshots
    01-happy-path/
      trip_intent.final.json
      conversation_summary.json
      observability_turn_aggregates.json
      mcp_tool_calls.json
    02-invalid-input-recovery/
      ... (same four files)
    03-catalog-lookup/
    04-rag-answer/
    05-provider-unavailable-fallback/
    06-urgent-handoff/
```

## Cross-reference: S-010 required scenarios -> fixture pair

| S-010 required scenario | Golden | Expected snapshot folder |
|---|---|---|
| Happy-path trip planning | `golden/01-happy-path-trip-planning.yaml` | `expected/01-happy-path/` |
| Invalid input recovery | `golden/02-invalid-input-recovery.yaml` | `expected/02-invalid-input-recovery/` |
| Catalog lookup | `golden/03-catalog-lookup.yaml` | `expected/03-catalog-lookup/` |
| RAG answer | `golden/04-rag-answer.yaml` | `expected/04-rag-answer/` |
| Provider-unavailable fallback | `golden/05-provider-unavailable-fallback.yaml` | `expected/05-provider-unavailable-fallback/` |
| Urgent or frustrated customer handoff | `golden/06-urgent-handoff.yaml` | `expected/06-urgent-handoff/` |

Every required scenario has a 1:1 golden plus a four-file expected snapshot (TripIntent final, ConversationSummary, TurnObservability list, McpToolCall list).

## Fixture conventions

1. **One source of truth per scenario.** The YAML golden is the script (turns + tool-call expectations + pass criteria). The four JSON files under `expected/<scenario>/` are the terminal artifacts a passing run must produce. If the golden and expected disagree, the golden wins and the expected is regenerated.
2. **All JSON expecteds validate against `docs/contracts/json-schema/`.** Each file's `schema_version` literal pins which TA-002 schema it conforms to (e.g. `trip_intent.v1`, `conversation_summary.v1`, `turn_observability.v1`, `mcp_tool_call.v1`). The validator at `tools/validate-fixtures.py` (TA-003 will add this) walks the table in this README and fails on any drift.
3. **All personas conform to `customer_profile.v1`.** Personas are PII-free; see [PII guard](#pii-guard-checklist).
4. **IDs are namespaced and deterministic.** `conversation_id = conv-gc-NNN`, `trip_intent_id = ti-gc-NNN`, `turn_id = t-NNN`, `tool_call_id = tc-gc-NNN-NNN`, `audit_id = audit-gc-NNN-NNN`, `idempotency_key = ik-gc-NNN-NNN`. Stable across runs so diffs are meaningful.
5. **Timestamps are anchored, not "now".** Use ISO 8601 UTC strings starting from the conversation's `created_at`. Latencies are explicit `latency_ms`.
6. **Currencies and amounts are realistic but symbolic.** AED and USD only in this wave; no real loyalty IDs, no real account numbers.
7. **Token usage is illustrative.** Numbers in `observability_turn_aggregates.json` are plausible (input/cached/output token splits and within per-turn budgets) but not measured. They exist so eval harness tests for the *shape* of token aggregation have a target. TA-010 will replace with measured values when the harness records real LLM calls.
8. **Tool-call expectations are partial-match.** Goldens list `tool_args_contain` rather than exact arg snapshots. The expected `mcp_tool_calls.json` is the *full* expected audit record; the YAML asserts the load-bearing subset.
9. **Schema-ref strings in mcp_tool_calls point at planned artifacts.** `catalog.json#/$defs/...` refs already exist; `mcp/<tool>.input.json` refs are placeholders for TA-007 MCP tool schemas (`retrieve_policy_context`, `create_quote_request`, `handoff_to_human_agent`). They are conventional, not load-bearing, until TA-007 ships those schemas.

## Replay rules: which fixtures feed which test command

| Test command | Reads | Writes / asserts |
|---|---|---|
| `test:eval` (agent-api, TA-003) | All `golden/*.yaml` + all `personas/*.json`. Replays the user turns against the agent with mocked LLM + mocked MCP. | Compares produced `TripIntent`, `ConversationSummary`, `TurnObservability` aggregates, and `McpToolCall` audit log against the matching `expected/<scenario>/*.json`. Diffs become regression alerts. |
| `test:contract` (agent-api, TA-003) | All `expected/*/*.json` and `personas/*.json`. | Validates each file against its declared `schema_version` in `docs/contracts/json-schema/`. Drift (additive: warn; required-field removal: fail) per `contracts.md` rules. |
| `test:contract` (travel-catalog, TA-004) | `expected/*/mcp_tool_calls.json` entries with `tool_name in {search_hotels, search_flights, retrieve_policy_context, create_quote_request, handoff_to_human_agent}`. | Asserts that the `args` in each fixture validate against the MCP tool's `input_schema` produced by TA-007, and that the `result_summary` shape matches `output_schema` projections. |
| `test:e2e` (cross-service) | Personas + a subset of goldens reduced to deterministic happy-path / fallback / handoff. | UX assertions only; does not consume the snapshot JSONs. |

`test:unit` does not read these fixtures.

## PII guard checklist

Every fixture passes the following before commit. The check is also part of `test:contract`'s PII gate.

- No real personal email addresses (no `@gmail.com`, no `@<personal-domain>`). Synthetic `@example.test` is allowed but not used in this set; we omit emails entirely.
- No phone numbers (E.164 or otherwise) longer than 9 digits in any string field. Times like `2026-06-03T15:01:00Z` are exempt.
- No real loyalty program IDs, frequent-flyer numbers, or partner credentials. `loyalty_memberships` is empty in every persona in this wave.
- No real first+last name combinations. Personas use `Demo Family Four`, `Demo Business Solo`, `Demo Leisure Couple`. No honorifics ("Mr X", "Dr Y").
- No real customer-quoted text with PII (e.g. "my passport number is..."). Free-text in goldens is generic.
- No real addresses; cities only (`Dubai`, `Phuket`, `Istanbul`, `London`, `Singapore`).

Verification: a regex grep for email, phone, credit-card, IBAN, and title+name patterns runs over `docs/testing/fixtures/` and must report zero matches. The reference script is shown in [Regeneration recipe](#regeneration-recipe).

## Regeneration recipe

A contract under `docs/contracts/json-schema/` changing is the trigger for re-snapping the matching expected files.

1. **Identify the affected files.** Map contract change -> impacted expected files:

   | Contract changed | Affected expected files |
   |---|---|
   | `trip_intent.json` (or `extracted_fact.json`) | every `expected/*/trip_intent.final.json` |
   | `summary.json` | every `expected/*/conversation_summary.json` |
   | `observability.json` | every `expected/*/observability_turn_aggregates.json` |
   | `mcp_tool_call.json` | every `expected/*/mcp_tool_calls.json` |
   | `customer_profile.json` | every `personas/*.json` |
   | `catalog.json` | the `args`/`result_summary` shape inside every `expected/*/mcp_tool_calls.json` whose `tool_name` is `search_hotels` or `search_flights` |
   | `conversation_event.json` | n/a in this wave (no event-stream snapshots yet); add when TA-003 records SSE streams. |

2. **Add or update fields by hand.** This wave has no generator; edits are manual. Keep diffs minimal — touch only the field the contract changed.

3. **Re-validate.** Run the script below from repo root. Every file must report OK.

```python
# tools/validate-fixtures.py (placeholder until TA-003 lands a real one)
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT     = Path(__file__).resolve().parents[1]
SCHEMAS  = ROOT / "docs/contracts/json-schema"
FIXTURES = ROOT / "docs/testing/fixtures"

resources = []
for f in sorted(SCHEMAS.glob("*.json")):
    s = json.loads(f.read_text())
    s["$id"] = f.name            # rewrite to local-name so relative $refs resolve
    resources.append((f.name, Resource(contents=s, specification=DRAFT202012)))
registry = Registry().with_resources(resources)

def make(schema_file, sub_def=None):
    s = json.loads((SCHEMAS / schema_file).read_text())
    s["$id"] = schema_file
    schema = {"$ref": f"{schema_file}#/$defs/{sub_def}"} if sub_def else s
    return Draft202012Validator(schema, registry=registry)

CHECKS = [
    ("personas/*.json",                                  "customer_profile.json", None),
    ("expected/*/trip_intent.final.json",                "trip_intent.json",      None),
    ("expected/*/conversation_summary.json",             "summary.json",          "ConversationSummary"),
    ("expected/*/observability_turn_aggregates.json",    "observability.json",    "TurnObservability"),  # list
    ("expected/*/mcp_tool_calls.json",                   "mcp_tool_call.json",    None),                 # list
]
# loop over CHECKS, validate each fixture (or each list element) against the validator and exit non-zero on any error.
```

4. **PII grep.** Run the regex set in [PII guard](#pii-guard-checklist) and confirm zero matches.

5. **Commit the schema change and snapshot updates together.** Per `contracts.md`, breaking contract changes require an ADR; the expected-file diff goes in the same commit so reviewers see the consumer-side impact.

## Long-term location

Per `chatbot-evaluation.md` ("Dataset Shape & Storage"), goldens and the eval harness eventually live under `agent-api/tests/eval/`:

```
agent-api/tests/eval/
  golden/<one yaml per conversation>
  expected/<one folder per scenario>
  personas/<json>
  harness/<replay + scoring code>
```

Until TA-003 lands, this directory is the canonical home. When TA-003 ships:

1. Move `golden/`, `expected/`, and `personas/` under `agent-api/tests/eval/` unchanged.
2. Replace this folder with a short pointer file.
3. Keep the cross-reference table above in sync with the new path.

## Cross-references

- [README.md](../README.md#required-e2e-scenarios) — the S-010 required-scenario list these fixtures fulfill.
- [chatbot-evaluation.md](../chatbot-evaluation.md) — golden YAML shape, scoring rubric, judge split.
- [per-service.md](../per-service.md) — which service runs which command against which fixtures.
- [contracts.md](../contracts.md) — schema-snapshot rules these expected files are subject to.
- [test-data.md](../test-data.md) — PII rules these fixtures implement.
- [open-questions.md](../open-questions.md) — eval-harness and judge open questions.
- `docs/contracts/json-schema/` — the schemas every expected file validates against.
