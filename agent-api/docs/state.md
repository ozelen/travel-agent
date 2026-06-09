# LangGraph State — Agent API (TA-003)

Status: Draft, owned by TA-003. Updated when graph nodes are implemented
in TA-015 (prompts) / TA-016 (memory). Field names match the TA-002
contracts verbatim — diverging here breaks contract tests.

## Why TypedDict not Pydantic

LangGraph's reducer machinery expects plain dicts. Pydantic validation
happens at two well-defined boundaries:

1. **API ingress / egress.** FastAPI handlers validate request and
   response models per TA-002.
2. **Extraction.** Each `intent_extract` node call validates its output
   against `trip_intent.v1` before persisting.

Inside the graph we want cheap merges and explicit reducer hooks. The
state shape is the contract; the validators sit at the edges.

## Root state

```python
class ConversationState(TypedDict, total=False):
    # Identity (frozen for the turn).
    conversation_id: str
    turn_id: str
    customer_id: str | None
    primary_language: str          # BCP-47

    # Inputs.
    user_message_text: str
    user_message_language: str

    # Working memory.
    trip_intent: TripIntentDraft
    recent_turns: RecentTurnWindow
    summary: SummaryHandle

    # Audit + budget.
    tool_calls: list[ToolCallLedgerEntry]
    token_budget: TokenBudgetCounters

    # Outputs.
    assistant_message_text: str
    assistant_message_language: str
    clarification_question: str | None
    handoff_reason: str | None
    error: str | None
```

## Sub-shapes

### `TripIntentDraft`

In-flight `trip_intent.v1`. Same field names; everything optional
because the user reveals fields turn by turn. The terminal `persist`
node validates against the full `trip_intent.v1` JSON schema before
writing to `extracted_fact_row` and updating
`conversation.trip_intent_id`.

### `RecentTurnWindow`

Bounded window of the most recent `(role, text, language)` tuples. The
token budget that controls eviction is
`AGENT_API_ROLLING_SUMMARY_TRIGGER_TOKENS`. When eviction fires, the
displaced turns are folded into `RollingSummary v(N+1)` and the
`SummaryHandle` is updated.

### `SummaryHandle`

Pointer to the latest `rolling_summary.v1` row for this conversation —
not the text itself. The text is loaded by the `compose` node on demand
to avoid carrying it through every state update.

### `ToolCallLedgerEntry`

One entry per MCP tool invocation made during this turn. Mirrors the
fields the graph uses to make routing decisions (was the call
successful, how many results, was authorization denied). The full
`mcp_tool_call.v1` audit row is written separately by the `persist`
node.

### `TokenBudgetCounters`

Running totals used by budget-guard nodes. Compared against:

- `AGENT_API_TOKEN_BUDGET_PER_TURN` — hard cap; if exceeded the turn
  emits `error` and ends.
- `AGENT_API_TOKEN_BUDGET_PER_CONVERSATION` — soft cap; warn + fall
  back to a cheaper model.

## Node topology (initial)

```
START
  └─ intent_extract
       └─ retrieve            (only when intent has open required fields)
            └─ catalog_lookup (only when intent.kind requires it)
                 └─ compose
                      ├─ clarify  (when missing_required_fields ≠ ∅)
                      └─ summarize (when recent_turns.token_count > trigger)
                            └─ persist
                                 └─ END
```

Each node is `async (ConversationState) -> ConversationState` and
returns only the keys it mutated. LangGraph merges partial updates.

## What is cached in Redis vs persisted

| State element | Redis (short-lived) | Postgres (durable) |
|---|---|---|
| `recent_turns` | yes — keyed by `conversation_id`, TTL 1h sliding | derivable from `message_content` |
| `summary` (handle only) | yes — keyed by `conversation_id` | full text in `rolling_summary` |
| `trip_intent` (live draft) | yes — fast read across turns | snapshotted to `extracted_fact_row` on each `persist` |
| `tool_calls` (current turn ledger) | yes — keyed by `turn_id` | audit rows in `mcp_call_event` |
| `token_budget` | yes — keyed by `conversation_id` | aggregated from `llm_usage_event` |
| Idempotency keys (per-client request) | yes — TTL 5 min | n/a |
| `customer_profile` | read-mostly cache in `customer_profile_snapshot` | source of truth lives in TA-016's durable store |

The Redis layout itself is owned by TA-016 — this table records the
contract, not the key naming.

## What is NOT in graph state

These intentionally live outside `ConversationState`:

- The full `rolling_summary` text — loaded by `compose` only when
  needed, never carried in state.
- The full `customer_profile` — accessed via `CustomerProfileSnapshotORM`.
- Raw provider payloads from catalog calls — only `result_summary` and
  optionally a `result_ref` reach the graph.
- LLM client and MCP client instances — resolved per-node via
  `Depends`-style accessors so tests can substitute mocks.

## Open questions

- LangGraph version pin. We declared `>=0.2.50` so `add_node`,
  `add_edge`, and `StateGraph` are stable. Lock to a minor before TA-015
  starts shipping prompts.
- Whether `recent_turns` should be reducer-merged or replaced wholesale
  per turn. Recommendation: replace; the graph runs one turn at a time.
- Streaming reducers for `assistant_message_text` — LangGraph's
  built-in streaming covers it; node code does not need a manual
  accumulator.
