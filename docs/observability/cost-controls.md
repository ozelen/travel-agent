# Token And Cost Controls

Status: Proposal (TA-010). Treats LLM token spend as a product-safety control, not only a finance dashboard.

## Why this exists

Without controls, a single runaway conversation (looping graph, broken prompt, abusive user, prompt-injection) can burn material money in minutes. Cost controls give Agent API a clear policy to:

1. Account every token to a model + purpose + conversation.
2. Cap spend per conversation and per tool.
3. Degrade gracefully under pressure (cheaper model, smaller context, refusal) before a hard cutoff.
4. Make budget actions observable to ops AND, when appropriate, to the customer.

## Accounting model

### Cost ledger (Postgres, Agent-API-owned)

Table: `llm_usage_event`. One row per LLM API call. Schema sketch — TA-002 owns the canonical shape:

| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK. |
| `conversation_id` | UUID | FK to conversation. |
| `turn_id` | UUID | FK to turn. |
| `llm_call_id` | UUID | Matches log/trace ids. |
| `provider` | text | |
| `model` | text | |
| `purpose` | enum | `chat`/`extraction`/`rag_answer`/`summarization`/`sentiment`/`translation`. |
| `tokens_prompt` | int | |
| `tokens_completion` | int | |
| `tokens_cached` | int | |
| `cost_usd_estimate` | numeric(12,6) | Computed from a versioned model price table. |
| `price_table_version` | text | For re-pricing later. |
| `latency_ms` | int | |
| `outcome` | enum | `ok`/`error`/`refused`/`fallback`. |
| `created_at` | timestamptz | |

Metrics (`llm_cost_usd_total`, `llm_tokens_total`) are derived; the ledger is the source of truth for finance and per-conversation enforcement.

### Tool cost accounting

MCP tool calls do not consume LLM tokens directly, but they can be expensive (provider API quotas, DB load). Track separately in `mcp_call_event` (Catalog-owned) with `tool_name`, `latency_ms`, `cost_units` (a tool-specific unit, e.g., provider-API calls).

## Budget scopes

| Scope | What it caps | Initial proposal |
|---|---|---|
| Global daily | Total `cost_usd` per env per day | Configurable; alerts well before cap. |
| Per-conversation | `cost_usd_estimate` summed over a single `conversation_id` | Soft warn at $X, fallback at $Y, hard cutoff at $Z. (Values TBD with product.) |
| Per-turn | `cost_usd_estimate` for one `turn_id` | Hard cap to prevent a single broken turn from draining the conversation budget. |
| Per-tool (per turn) | Tool invocation count or provider-units per `turn_id` | Prevents loops calling `catalog.search` repeatedly. |
| Per-user (if authenticated) | Daily / monthly cost per user | Anti-abuse + capacity planning. |

All values are config, not code; defaults live in `agent-api/config/cost.yaml` (proposed path, owned by TA-003).

## Enforcement state machine (per conversation)

```
            +---------+   spend > warn_threshold   +----------+
            | NORMAL  | ---------------------------> | WARNED  |
            +---------+                              +----------+
                 |                                        |
                 | spend > fallback_threshold             | spend > fallback_threshold
                 v                                        v
            +---------------------------+
            | FALLBACK (cheaper model,  |
            |   smaller context window) |
            +---------------------------+
                 |
                 | spend > cutoff_threshold OR per-turn cap hit
                 v
            +---------+
            | CUTOFF  |  → agent refuses further LLM work this conversation,
            +---------+    offers handoff to human, conversation stays open for UI.
```

State transitions are sticky for the rest of the conversation (no downgrades within the same conversation).

## Degradation strategies (FALLBACK behaviors)

In order of preference, applied additively:

1. **Model swap** — switch chat purpose to a cheaper/faster model (e.g., flagship → small model). Configurable mapping.
2. **Context trim** — drop oldest non-essential turns from prompt; keep system prompt, extracted profile, last N turns, and retrieved RAG.
3. **Disable optional purposes** — skip `sentiment`, skip `translation` if not strictly required.
4. **Tighten RAG** — lower `k`, raise score threshold; skip retrieval if a recent answer can be reused.
5. **Refuse expensive tool calls** — block `catalog.search` retries beyond a per-turn cap; surface "I've already checked that, here's what I found" instead.

## Surface to UI vs. silent log

| Action | UI surfaced? | How |
|---|---|---|
| `WARNED` | No | Logged + metric + trace event only. |
| `FALLBACK` (model swap, context trim) | No by default | Logged. Optional dev-mode banner. |
| `FALLBACK` (skip translation / RAG degraded) | Conditional | If output quality is materially affected, the assistant message includes a soft disclosure ("I've kept this short to respond quickly"). |
| `CUTOFF` | Yes | Assistant message explains we can't continue this conversation now and offers a human handoff path. Conversation is NOT terminated server-side; the channel stays open for the human. |

Never expose raw cost numbers to the customer. Internal-only.

## Anomaly detection (operational)

In addition to thresholds, alert on:

- Sudden change in `cost_per_conversation_p95` vs. 7-day baseline (`> +50%`).
- Sudden change in `llm_tokens_total` rate (`> +3 sigma`).
- One conversation crossing a "huge" floor (`cost_usd > 10 × p99`) → page on call.
- Sustained `llm.context_window_utilization_ratio > 0.9` → likely a prompt-growth bug.

## Open levers (config, not code)

- Model price table (versioned, ships as data).
- Model-swap mapping per `purpose`.
- All four threshold values per scope.
- Per-tool max-calls-per-turn.
- Whether anonymous users have a lower budget than authenticated.

## Out of scope here

- Vendor selection (LLM provider, model SKUs).
- Customer-facing billing (none in MVP).
- Per-tenant quotas (single-tenant for MVP per ADR-0001 context).
