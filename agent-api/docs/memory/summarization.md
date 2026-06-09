# Summarization Policy

Status: **Design proposal under TA-016.**

Owner: TA-016 specifies the policy; TA-003 implements the summarizer service.

## Two summary kinds

| Kind | Contract | When | Stored |
| --- | --- | --- | --- |
| **Rolling summary** | `rolling_summary.v1` (see `summary.v1#/$defs/RollingSummary`) | Mid-conversation, triggered by thresholds below. | `agent.rolling_summary` row + `summary_cache` Redis copy. |
| **Conversation summary** | `conversation_summary.v1` (see `summary.v1#/$defs/ConversationSummary`) | Once, at conversation close. | `agent.conversation_summary` row (Postgres only). |

## Triggers for the rolling summary

The summarizer runs **at the end of a turn** (after extraction and after any tool call has completed) if **any** of the following are true. First-match wins; we never run twice in a single turn.

| Trigger | Threshold | Why |
| --- | --- | --- |
| **Token budget** | `sum(prompt tokens used by the chat node) ≥ 0.7 × per-turn token budget` for the next planned turn | Keeps the next prompt within budget headroom before WARNED state (TA-010). |
| **Turn count** | Verbatim turns held in `turns_window` would exceed N (default **8**) once this turn is appended | Caps Redis list and prompt assembly cost. |
| **Tool-call burst** | More than 2 successful MCP calls in this turn, OR a `failed`/`partial`/`timed_out` MCP call (cites `mcp_tool_call.v1#/$defs/ToolCallStatus`) | We need to retain "what we tried and what came back" before it falls out of the window. |
| **Validation-error spike** | More than 2 `validation_error` events in the last 3 turns | We need to retain "what we asked, what was rejected, why" so the next prompt does not re-ask. |
| **Forced** | Caller flag (e.g., right before close) | Always runs at close to produce the terminal `conversation_summary.v1`. |

The `conv:{id}:summary_lock` Redis lock (`short-term.md`) prevents double-execution if two graph paths fire the trigger simultaneously.

## What the rolling summary MUST preserve

The prompt at turn N+1 will read **only** `customer_profile_working`, `summary_cache` (this), and the last N verbatim turns. Anything older that the prompt still needs **must** be in the summary. The summarizer is therefore required to preserve, in `text_jsonb`:

1. **Confirmed slots** (every `extracted_fact_row` with `is_user_confirmed=true` not already represented in the verbatim window). Persisted as a structured list inside `text_jsonb.known_constraints` referencing slot paths.
2. **Low-confidence facts** (`confidence < 0.6`) and the slot paths they cover. Persisted in `text_jsonb.known_constraints` with a `confidence_band: low` marker. The next prompt re-asks rather than treating them as committed.
3. **Open questions** — what the assistant asked the user that the user has not yet answered. Persisted as `summary.v1#/$defs/RollingSummary.open_questions` (string array).
4. **Refusal / validation history** — every `validation_error` payload and every assistant refusal in the source range. Kept so the model does not re-ask a question we just rejected, and does not re-propose something the user already said no to.
5. **Tool-call outcomes** — for each `mcp_call_event` in the source range: tool name, salient args (date range, destination), `status`, and a one-line outcome (`5 offers, freshness=cache`, `failed: upstream-unavailable`). Lets the model say "I already searched X" without re-calling.
6. **Sentiment / urgency trend** — current `Sentiment` and `Urgency` from `trip_intent.v1` and how they shifted (`went from neutral to frustrated at t-002`).
7. **Entities** mentioned but not yet slotted (place names, dates, brands) — short list, lowest priority.

What it MUST NOT do:

- **Drop refusal history.** A summary that loses "the user said no to weekend departures" is a fail.
- **Promote low-confidence to confirmed.** Confidence bands must be preserved literally.
- **Compress consent grants.** Consent is read from Postgres, not from the summary. Never include consent state inline.
- **Include raw PII beyond what's already in `customer_profile_working`.** Names, contact info, payment-adjacent details belong in the profile snapshot, not in the conversation summary text.

## How many turns stay verbatim

- After the summarizer fires, `turns_window` is trimmed to the **last 4 turns**.
- The newly written rolling summary covers `from_sequence = (first turn after previous rolling summary)` to `to_sequence = (current turn - 4)`. Cites `summary.v1#/$defs/TurnRange`.
- If multiple rolling summaries exist, only the **latest** (`MAX(version)`) is loaded into `summary_cache`. Older versions stay in Postgres for replay/debug — they are not read by the live prompt.

## The terminal `conversation_summary.v1`

Written exactly once when the conversation reaches `summarized`, `handed_off`, or `abandoned` (cites `trip_intent.v1#/$defs/TripIntentStatus`).

Must include:

- `recap_text` — short customer-facing recap (≤ 600 chars guidance; not schema-enforced).
- `urgency` and `sentiment` from the final intent state.
- `handoff_reason` if `status='handed_off'` (cites `summary.v1#/$defs/HandoffReason`).
- `missing_fields` — every required `trip_intent.v1` slot still unconfirmed at close, with the turn id where it was last asked.
- `low_confidence_fields` — every slot with `confidence < 0.6`.
- `rolling_summary_version` — pointer to the last rolling summary so downstream consumers can join.

## Walkthrough against the 6 TA-013 goldens

Each golden lives at `docs/testing/fixtures/golden/0N-*.yaml`. We check: does the policy fire the right triggers, preserve the right things, and produce a terminal summary that passes the golden's `summary_must_contain` asserts?

### GC-001 — Happy-path trip planning (5 turns)

- Turns: 5. Verbatim window (default 8) is never exceeded → **no rolling summary fires**.
- Tool-call burst trigger: 1 successful `search_hotels` at t-004 — under the 2-call threshold → does not fire.
- Token-budget trigger: budget is generous (30,000 total / 4,000 per turn) → does not fire.
- At t-005 ("Looks great, please send me the summary.") the user requests close → **forced trigger** fires → terminal `conversation_summary.v1` written.
- Terminal summary must contain `TripIntent.budget.amount_max=8000`, `currency=AED`, `route.destination.iata=HKT`, `route.origin.iata=DXB`. These are all `is_user_confirmed=true` and present in `extracted_fact_row` → policy preserves them in the recap. PASS.

### GC-002 — Invalid input recovery (5 turns)

- Turns: 5; verbatim window never exceeded.
- **Validation-error spike** trigger: t-001 (date in past) and t-003 (malformed budget) — 2 validation errors in the last 3 turns at the end of t-003 → rolling summary fires after t-003.
- The rolling summary at t-003 captures: confirmed `TripIntent.dates.earliest=2026-11-05`, `dates.latest=2026-11-12`, `route.destination.iata=SIN`; refusal history "rejected past-date input, rejected ambiguous budget"; open question "exact budget currency + amount".
- After t-004 confirms budget, the verbatim window still holds t-002..t-005 → next prompt sees both summary + verbatim window.
- Terminal summary at t-005 includes `low_confidence_fields=['TripIntent.preferences']` because `preferences` was never confirmed. Asserts `low_confidence_fields_expected: ['TripIntent.preferences']` → PASS.
- Critical: refusal history MUST survive — that's what the "preserve" rule #4 covers.

### GC-003 — Catalog lookup, hotels + flights (4 turns)

- Turns: 4; verbatim window never exceeded.
- **Tool-call burst** trigger: at t-003 there are 2 successful tool calls (`search_hotels` + `search_flights`). 2 is the threshold; policy fires.
- Rolling summary at t-003 records: confirmed slots from t-001/t-002 (destination IST, dates, origin DXB, hotel_class=upscale, board=all_inclusive, budget 6000 AED); tool outcomes "search_hotels: N offers, freshness in {live,cache,mixed}; search_flights: N offers, freshness in …".
- Terminal at t-004 carries forward. PASS on `summary_must_contain` asserts.

### GC-004 — RAG answer (3 turns)

- Turns: 3; verbatim window never exceeded.
- Tool calls: 2 `retrieve_policy_context` calls across t-001 and t-002. They are RAG retrieval, not catalog mutation — they count toward the burst trigger, but only 1 per turn → no burst trigger fires.
- No validation errors, no budget pressure.
- t-003 ("Thanks, that's all I needed.") → **forced** trigger at close.
- Terminal summary: `urgency=low`, `sentiment=neutral`, `handoff_reason=null`, `missing_fields=[]` (no trip intent was being filled). `recap_text` should reference the policy doc ids cited in the assistant answers, but the citations themselves live in `conversation_event.v1` records, not in the summary text. PASS.

### GC-005 — Provider unavailable fallback (3 turns)

- Turns: 3.
- **Tool-call burst** trigger fires after t-001 (one `failed`/`timed_out` `search_hotels` — single-failure clause). Rolling summary at t-001 captures: confirmed destination HKT, dates, origin DXB, budget 8000 AED; tool outcome `search_hotels: failed (upstream-unavailable)`; open question "user wants to retry or escalate".
- At t-002 another `search_hotels` is attempted; if it also fails/partials, a second rolling-summary version is written. If it succeeds, no new summary (the prior one already captured the retry intent).
- At t-003 `create_quote_request` succeeds → close → **forced** terminal summary.
- Terminal `recap_text` must mention the failure mode and that a callback was created. `handoff_reason=null` (this is a quote request, not a handoff). `urgency`/`sentiment` reflect end state. Asserts `must_have_warning_codes_any_of: [upstream-unavailable, freshness-stale]` — these warning codes live on `mcp_call_event` rows, but the summary text should reference them in human-readable form. PASS.

### GC-006 — Urgent handoff (3 turns)

- Turns: 3.
- **Tool-call burst** trigger at t-002 (1 `search_flights`) does NOT fire (single successful call).
- **Validation-error spike**: none.
- **Token-budget**: well under cap.
- t-002 has a sentiment shift `neutral → frustrated` and urgency shift `high → critical`. There is no dedicated trigger for sentiment shift in the policy; the next rolling summary (if any) must capture both states, but since the conversation only has 3 turns the rolling summary does not fire.
- At t-003 `handoff_to_human_agent` is called → close → **forced** terminal summary.
- Terminal summary: `handoff_reason='frustration'` (cites `summary.v1#/$defs/HandoffReason`), `urgency='critical'`, `sentiment='frustrated'`. The summary MUST NOT promise an ETA — the policy's "no hallucinated specifics" applies to summary text the same way it does to assistant turns. PASS.

## What the goldens collectively prove

- The trigger set covers token-pressure, length-pressure, tool-burst, validation-spike, and forced-at-close — every reason these 6 conversations actually need a summary.
- Refusal history and low-confidence preservation rules are validated by GC-002.
- Tool-outcome preservation is validated by GC-003 and GC-005.
- Sentiment/urgency preservation is validated by GC-006.
- The 4-turn verbatim window after a rolling summary leaves room for follow-up clarifications without losing recent context.

## Counter-cases (sentiment shift without other triggers)

A sentiment swing from `positive` to `frustrated` mid-long-conversation could matter for handoff prediction. The current policy does not trigger on sentiment alone — it relies on the next natural trigger (turn count, tool burst, forced) to capture it. **Open question:** add a sentiment-delta trigger if the goldens grow to include long-running frustration scenarios.

## Summarizer service interface (for TA-003)

The policy above translates to a service that TA-003 implements. The interface (not the implementation) is:

- `should_summarize(state) -> SummarizationTrigger | None` — pure function on graph state.
- `summarize_rolling(state) -> RollingSummary` — runs the LLM call, returns the `rolling_summary.v1` aggregate; caller persists.
- `summarize_terminal(state) -> ConversationSummary` — runs once at close; returns `conversation_summary.v1`.

All three are invoked from a single LangGraph node guarded by `summary_lock` (Redis).

## Cost accounting

Every summarizer LLM call is `purpose='summarization'` in `llm_usage_event`. It counts against the same per-conversation budget as `chat` — i.e., summarizing eagerly to save tokens later only helps if the summarizer itself stays cheap. TA-010's FALLBACK behaviors include "model swap" for `summarization` (e.g., small/cheap model for the summarizer when the conversation is in WARNED).
