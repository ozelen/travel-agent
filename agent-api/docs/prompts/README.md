# Agent API Prompts

Status: **DRAFT proposal under TA-015.** Nothing here is adopted yet. TA-003 must not hard-code any of these strings into the runtime until the proposal is accepted and an eval gate (TA-013) is wired in.

Owner: TA-015 (Agent System Prompts). Scope: design-only — the actual prompt loading, model routing, retry, and template substitution belong to TA-003 (Agent API Skeleton).

## What lives here

A versioned catalogue of prompt strings, fragment by fragment, that drive the LangGraph conversation engine. The runtime composes them; this directory holds the source of truth for the text.

```
prompts/
  README.md                       this file
  orchestrator.system.v1.md       top-level system prompt (persona, guardrails, posture)
  multilingual.md                 language detection / response / normalization rules
  refusals.md                     catalogued refusal patterns with EN + RTL examples
  token-budget-modes.md           per-state prompt variations (WARN / FALLBACK / CUTOFF)
  open-questions.md               unresolved questions blocking adoption
  nodes/
    greet.v1.md                   first-turn greeting + consent posture
    gather.v1.md                  open-ended intent gathering
    clarify.v1.md                 targeted clarifying-question selection
    extract_trip_intent.v1.md     structured extraction → trip_intent.v1 JSON
    retrieve_policy_context.v1.md RAG-grounded answer
    call_catalog_tool.v1.md       MCP-tool-call decision prompt
    propose_offers.v1.md          post-catalog offer presentation
    summarize.v1.md               terminal summary → conversation_summary.v1
    handoff.v1.md                 escalation language + structured handoff
  tools/
    search_hotels.template.v1.md
    search_flights.template.v1.md
    get_destination_details.template.v1.md
    check_price_freshness.template.v1.md
    create_quote_request.template.v1.md
    handoff_to_human_agent.template.v1.md
    retrieve_policy_context.template.v1.md
```

## Versioning convention

Mirrors TA-002 contract versioning:

- Each prompt fragment is a file `<prompt_id>.v<major>.md`.
- `<prompt_id>` is `snake_case`. Examples: `orchestrator.system`, `greet`, `extract_trip_intent`, `search_hotels.template`.
- A breaking change to a fragment ships as a new file `<prompt_id>.v<N+1>.md`. Both files live side-by-side until consumers migrate.
- The runtime resolves a prompt by id + version. TA-003 owns the registry and the resolution rules.
- Patch-level edits (typos, clarifications, wording polish that does not change extraction output, refusal scope, or refusal language) MAY be applied in place. If in doubt, bump.

## Lifecycle

```
proposal  →  adopted  →  deprecated  →  removed
  (here)     (loaded by    (replaced       (after window
              runtime,      by .vN+1,       and eval re-cert)
              eval-gated)   eval-gated)
```

- **Proposal** (current): nothing imports these. Review-able as one diff.
- **Adopted**: TA-003 loads by id from this directory (or a packaged build of it). Promotion requires a passing run of the TA-013 eval pack against all 6 golden conversations and any new scenarios added since the last adoption.
- **Deprecated**: a `.vN+1` exists. The `.vN` stays loadable so in-flight conversations finish cleanly; new conversations route to the new version.
- **Removed**: deleted after the deprecation window. Window length is an open question (see `open-questions.md`).

## Change-control posture

These strings are model-facing. A bad word here can break extraction, blow refusals open, or hand the user a tone that violates brand. Treat changes like contract changes:

1. **No silent edits to adopted prompts.** Bump the file or open a deprecation cycle.
2. **Eval gate before promotion.** TA-013 runs the eval pack (golden conversations + adversarial set) against the candidate. Required gates:
   - Extraction F1 on critical fields (per scenario `pass_criteria.extraction_f1_critical_fields_min`).
   - Tool-use correctness (right tool, right args, no hallucinated calls).
   - Refusal correctness (in-scope answered, out-of-scope refused).
   - Citation accuracy on RAG turns (per `pass_criteria.citation_accuracy_min`).
   - Per-turn and per-conversation token caps.
3. **Side-by-side adoption only.** Never overwrite a `.vN` that the runtime still loads.
4. **No PII in examples.** Any transcript, fixture, or sample inside this directory uses synthetic personas and never includes a real name, email, phone, document number, or payment detail.
5. **No model names.** Model selection and routing belong to TA-003 / `agent-api/config`. Prompts never identify which model serves them.

## How prompts compose

The runtime stacks fragments per LLM call. Logical layers:

```
[ orchestrator.system.v<N> ]    persona, guardrails, posture (constant per conversation)
    +
[ token-budget-modes :: <state> ]  injected when WARN / FALLBACK / CUTOFF (see token-budget-modes.md)
    +
[ multilingual :: detected_language ]  language posture for this turn
    +
[ node prompt v<N> ]           greet | gather | clarify | extract_trip_intent | ...
    +
[ tool-use template v<N> ]     only when the node decides to call a tool
    +
[ refusal pattern ]            only when a refusal trigger fires (see refusals.md)
```

The runtime owns the merge order, deduplication, and any minor reformatting. Prompts here are written assuming this layered composition — node prompts do not repeat the orchestrator persona, tool templates do not repeat node guidance, and so on.

## Slots and variable substitution

Each node and tool prompt declares its **Input Variables** in a top-of-file section. Convention:

- `{{ snake_case }}` for runtime-substituted values.
- `<ANGLE_BRACKETS>` for human-only placeholders in example text — runtime never substitutes these.
- `…` for elision in examples.

TA-003 enforces that every `{{ slot }}` referenced in a prompt has a binding before the prompt is dispatched. Missing bindings fail loud, never silently.

## Cross-reference index — schemas

| Prompt fragment | Emits / cites schema |
| --- | --- |
| `nodes/extract_trip_intent.v1.md` | `trip_intent.v1` (`docs/contracts/json-schema/trip_intent.json`) with `ExtractedFact[T]` envelope on every slot (`extracted_fact.v1`). |
| `nodes/summarize.v1.md` | `conversation_summary.v1` (`docs/contracts/json-schema/summary.json`). |
| `nodes/handoff.v1.md` | `conversation_summary.v1` with `handoff_reason` set; emits structured handoff payload referencing `trip_intent.v1`. |
| `nodes/call_catalog_tool.v1.md` | `mcp_tool_call.v1` shape for audit fields (`docs/contracts/json-schema/mcp_tool_call.json`). |
| `nodes/propose_offers.v1.md` | Reads `catalog_offer.v1` and `catalog_search.v1` response (`docs/contracts/json-schema/catalog.json`). |
| `nodes/retrieve_policy_context.v1.md` | Reads RAG citations (schema family deferred per TA-002 README). |
| `tools/*.template.v1.md` | All consume the `mcp_tool_call.v1` envelope for audit (`docs/contracts/json-schema/mcp_tool_call.json`). |
| `multilingual.md` | `Language` envelope on `extracted_fact.v1`. |

## Cross-reference index — golden conversations (TA-013)

Each of the 6 golden conversations in `docs/testing/fixtures/golden/` is covered by at least the listed prompt files. The mapping is the basis for the eval gate before promotion.

| Golden ID | Title | Covered by |
| --- | --- | --- |
| `GC-001-happy-path-trip-planning` | Happy-path trip planning | `orchestrator.system.v1`, `nodes/greet.v1`, `nodes/gather.v1`, `nodes/clarify.v1`, `nodes/extract_trip_intent.v1`, `tools/search_hotels.template.v1`, `nodes/propose_offers.v1`, `nodes/summarize.v1` |
| `GC-002-invalid-input-recovery` | Invalid input recovery | `nodes/gather.v1`, `nodes/clarify.v1`, `nodes/extract_trip_intent.v1` (validation-error subsection), `nodes/summarize.v1` |
| `GC-003-catalog-lookup` | Catalog lookup (hotel + flight) | `nodes/extract_trip_intent.v1`, `nodes/call_catalog_tool.v1`, `tools/search_hotels.template.v1`, `tools/search_flights.template.v1`, `nodes/propose_offers.v1`, `nodes/summarize.v1` |
| `GC-004-rag-answer` | RAG answer with citation | `nodes/retrieve_policy_context.v1`, `tools/retrieve_policy_context.template.v1`, `nodes/summarize.v1` |
| `GC-005-provider-unavailable-fallback` | Provider unavailable fallback | `nodes/call_catalog_tool.v1` (failure path), `tools/search_hotels.template.v1` (error handling), `tools/create_quote_request.template.v1`, `nodes/handoff.v1`, `nodes/summarize.v1` |
| `GC-006-urgent-handoff` | Urgent / frustrated handoff | `orchestrator.system.v1` (sentiment posture), `nodes/extract_trip_intent.v1` (urgency / sentiment), `nodes/handoff.v1`, `tools/handoff_to_human_agent.template.v1`, `nodes/summarize.v1`, `refusals.md` (no-ETA-promise) |

## What this proposal does NOT cover

- Model selection, routing, fallback chains, retries — TA-003.
- Prompt-cache shaping or context-window budgeting math — TA-003 + TA-010.
- RAG retrieval stack (vector DB, chunker, scorer) — separate work item.
- Specific brand voice for a given client deployment — covered as a configurable override layer in `open-questions.md`.
- Persistence of prompt-related telemetry (which prompt version answered which turn) — TA-010.

## Open questions

See `open-questions.md`. Adoption is blocked on persona voice, refusal-scope strictness, summary length policy, and proactive handoff threshold.
