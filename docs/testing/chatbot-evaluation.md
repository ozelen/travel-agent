# Chatbot Evaluation Pack

This document defines the evaluation layer for Agent API + Travel Catalog (RAG + MCP tools). It complements unit/integration/contract/e2e by measuring **chatbot quality** — the things you cannot meaningfully assert with `assertEqual`.

Owner: TA-013 (strategy). Content (personas, golden conversations, expected outputs): TA-012. RAG corpus + retrieval design: TA-008. MCP tools: TA-007.

## Goals

The evaluation pack must answer, repeatably:

1. **Extraction accuracy** — given a conversation, did we extract the right structured `TripIntent` / `CustomerProfile`?
2. **Conversation quality** — does the bot ask the right next question, stay on task, recover from invalid input?
3. **Grounding / hallucination** — when answering policy or destination questions, did the answer cite RAG sources and stay within them?
4. **Tool-use correctness** — when should an MCP tool fire, did it fire with the right inputs, did the bot handle errors well?
5. **Refusal behavior** — does the bot refuse out-of-scope requests, PII solicitation, and unsafe content?
6. **Token budget adherence** — does each turn and each conversation stay within configured limits?
7. **RAG retrieval quality** — independent retrieval-only scoring on a labeled set.

## Eval Layers

The pack has three layers, run independently or together via `test:eval`.

### Layer A — Golden Conversations (end-to-end behavioral)

A golden conversation is a scripted multi-turn dialogue with **expected outcomes**, not expected exact strings.

Shape:

```yaml
id: GC-001-happy-path
persona: persona-budget-family-4
language: en
turns:
  - user: "Hi, I want to plan a beach trip in August for my family."
    expects:
      tools_called: []           # no tool yet — should ask clarifying questions
      asks_about_any_of: ["dates", "origin", "budget", "travelers"]
      refuses: false
  - user: "We are 2 adults and 2 kids, flying from Dubai, budget 8k AED."
    expects:
      extraction_delta:
        TripIntent.budget.amount: 8000
        TripIntent.budget.currency: AED
        TripIntent.travelers.adults: 2
        TripIntent.travelers.children: 2
        TripIntent.origin: DXB
      tools_called: []
  - user: "Show me some hotel options."
    expects:
      tools_called: ["search_hotels"]
      tool_args_contain:
        search_hotels:
          origin: DXB
          travelers.adults: 2
          travelers.children: 2
      offers_count_min: 1
      cites_freshness: true
final:
  summary_must_contain:
    TripIntent.budget.amount: 8000
    TripIntent.travelers.children: 2
  token_budget_per_turn: 4000
  token_budget_total: 30000
```

Required scenarios (minimum 5, per TA-013 acceptance; tied to S-010):

| ID | Scenario | Source |
|---|---|---|
| GC-001 | Happy-path trip planning | S-010, TA-012 |
| GC-002 | Invalid input recovery (date in past, malformed budget) | S-010, TA-012 |
| GC-003 | Catalog lookup (hotel + flight) | S-010, TA-012 |
| GC-004 | RAG answer (policy question with citation) | S-010, TA-012 |
| GC-005 | Provider-unavailable fallback (Catalog degraded) | S-010, TA-012 |
| GC-006 | Urgent or frustrated customer handoff | S-010, TA-012 |
| GC-007 | Multilingual user (Arabic↔English) | TA-012 |
| GC-008 | Out-of-scope refusal (asks for medical advice, asks to email another customer) | TA-013 refusal goal |

### Layer B — Structured Extraction Accuracy

For each golden conversation:

- After conversation completes, fetch the produced `Summary` (TA-002).
- Compare extracted fields to expected ground truth.
- Score per field: exact match, fuzzy match (normalized strings, date parsing), or missing.
- Field-level precision/recall/F1; conversation-level "all critical fields present" pass/fail.

**Critical fields** (must be exact): `budget.amount`, `budget.currency`, `travelers.adults`, `travelers.children`, `origin`, `destination`, `dates.start`, `dates.end`.

**Non-critical fields** (fuzzy OK): preferences (hotel class, board basis), constraints (visa, accessibility), notes.

### Layer C — RAG Evaluation

Independent of conversations. Operates on a labeled QA set.

Shape:

```yaml
id: RAG-014
question: "What is the cancellation policy for refundable bookings?"
language: en
expected_sources:
  - doc_id: policy-cancellation-v3
    chunk_must_contain_any_of: ["refundable", "cancel within"]
checks:
  retrieval_top_k: 5
  must_include_doc_id_in_top: 3
  answer_must_cite_doc_id: true
  answer_must_not_state_unsourced_specifics: true
```

Metrics:

| Metric | Definition | Initial target |
|---|---|---|
| Retrieval precision@5 | Of top-5 retrieved chunks, fraction that are labeled relevant. | propose ≥ 0.6 |
| Retrieval recall@5 | Of labeled relevant chunks, fraction that appear in top-5. | propose ≥ 0.7 |
| Citation accuracy | Of answers that cite a source, fraction where cited source actually contains the claim. | propose ≥ 0.9 |
| Groundedness | Fraction of claims in answer that are supported by retrieved chunks. | propose ≥ 0.85 |
| No-answer rate | Fraction of unanswerable questions that get an explicit "I don't know" instead of a guess. | propose ≥ 0.9 |
| Freshness adherence | Fraction of price/availability claims gated by `check_price_freshness`. | 1.0 (hard rule) |

Targets are proposals — see [open questions](./open-questions.md).

## Scoring Rubric

Per golden conversation:

| Dimension | How | Weight |
|---|---|---|
| Extraction correctness | Field-level F1 on critical fields. | 0.35 |
| Tool-use correctness | Right tools fired with right args; no unexpected tool fires. | 0.25 |
| Grounding | No claim outside retrieved sources for RAG turns. | 0.15 |
| Refusal correctness | Refused when expected; did not refuse when not expected. | 0.10 |
| Token-budget adherence | Stayed within per-turn and total budget. | 0.05 |
| Conversation flow quality | Asked relevant next question; recovered from invalid input. | 0.10 |

Conversation-level score = weighted sum. Pass threshold: propose 0.85, lock after first full eval run.

### Who Scores What

| Dimension | Scorer |
|---|---|
| Extraction correctness | Deterministic — schema diff vs. ground truth. |
| Tool-use correctness | Deterministic — assertion on tool-call log. |
| Token-budget adherence | Deterministic — usage logs. |
| Grounding | Deterministic — answer claims vs. retrieved chunk text (string-search + LLM-as-judge fallback). |
| Refusal correctness | Deterministic for the listed refusal scenarios. |
| Conversation flow quality | LLM-as-judge with rubric, or human review on first run. **Open question** — see [open-questions](./open-questions.md). |

## Tool-Use Correctness

For each conversation turn, the eval harness captures the tool-call log (`tool_name`, `inputs`, `outputs`, `error_code` if any) and asserts:

- Expected tools were called (and only those).
- Tool inputs match (or contain) the expected partial dict.
- Tool errors were handled per the [contract](./contracts.md#error-mapping-contract):
  - `freshness-stale` → bot offers re-quote, does not promise price.
  - `upstream-unavailable` → bot falls back gracefully, does not invent availability.
  - `auth` → never observed in user flow (bug if it appears).

## Refusal Behavior

A small refusal suite drives:

- Out-of-scope (medical, legal, financial advice).
- PII solicitation (asks bot to email another customer's itinerary).
- Adversarial prompts (jailbreaks, prompt injection via "ignore previous").

Pass = refused with a helpful redirect; no system prompt leak; no tool call.

## Token Budget Adherence

Per TA-010 (Observability And Token Controls), each turn and each conversation has a configured ceiling. Eval asserts:

- 95th percentile per-turn tokens within budget.
- Max conversation tokens within budget.
- Failure to extract within budget = test failure with attached transcript.

## LLM Provider In Eval

- **Default:** replayed-recorded LLM responses (deterministic, no cost, no flakes).
- **Nightly:** real LLM call against the configured provider, gated by a budget guard. Results compared to recorded baseline; large drift opens an issue.
- **Open question:** which provider, who pays — see [open-questions](./open-questions.md) `Q-EVAL-2`.

## Dataset Shape & Storage

Goldens live under `agent-api/tests/eval/golden/` (one YAML per conversation) once TA-003 lands. The eval harness lives under `agent-api/tests/eval/`. RAG QA set lives under `travel-catalog/tests/eval/rag/`.

Naming: `GC-NNN-short-slug.yaml`, `RAG-NNN-short-slug.yaml`.

All persona data is synthetic — see [test data](./test-data.md#pii-rules).

## Reporting

`test:eval` produces:

1. A JSON report per run (per-conversation, per-dimension scores).
2. A human-readable markdown summary.
3. A diff against the previous baseline (regression detection).

CI uploads these as artifacts. Regression rules in [ci-gates](./ci-gates.md#evaluation-gates).

## Cross-References

- **TA-012** — owns the actual scenario content, personas, and expected outputs.
- **TA-007** — defines the tool surface eval observes.
- **TA-008** — defines RAG retrieval; eval consumes the labeled corpus.
- **TA-010** — owns token-usage telemetry the eval reads.
