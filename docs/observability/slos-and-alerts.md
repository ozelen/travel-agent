# SLOs And Alerts

Status: Proposal (TA-010). Numbers are starting points to negotiate with product/ops, not commitments.

## SLO style

- User-facing SLOs measured at Agent API edge.
- Internal SLOs (MCP, RAG, ingestion) measured server-side.
- Windows: 30-day rolling.
- Error budget = `1 - SLO`.

## Proposed user-facing SLOs

| SLO | Indicator | Target | Window | Notes |
|---|---|---|---|---|
| Chat availability | `1 - (5xx + sse_stream_errors) / total_requests` on `/v1/messages` | 99.5% | 30d | Excludes planned maintenance windows. |
| First-token latency | `sse_first_token_seconds` P95 | < 3.0s | 30d | Negotiable per QA scenario "Responsiveness". |
| Turn completion latency | `agent.turn` duration P95 | < 12s | 30d | Conversation feel. |
| Catalog freshness | `catalog_freshness_seconds{entity="hotel"}` | < 24h (P99) | 30d | Aligns with ingestion cadence (TBD). |
| RAG answer quality (proxy) | `1 - rag_low_confidence_total / rag_retrievals_total` | > 90% | 30d | Proxy only; real eval comes from TA-012. |

## Proposed internal SLOs

| SLO | Indicator | Target |
|---|---|---|
| MCP tool error rate | `mcp_tool_call_errors_total / mcp_tool_calls_total` per tool | < 1% |
| MCP tool P95 latency | `mcp_tool_call_duration_seconds` P95, per tool | < 800ms (search), < 2s (quote) |
| LLM error rate | `llm_call_errors_total / llm_calls_total` per model | < 2% |
| LLM P95 latency | `llm_call_duration_seconds` P95, per purpose | < 6s (chat), < 3s (extraction) |
| Ingestion job success | Celery task success rate per task | > 98% |

## Cost SLO / guardrail

This is a guardrail, not a customer SLO:

| Indicator | Target |
|---|---|
| `conversation_cost_usd` P95 | < $X (TBD with product, see `cost-controls.md`). |
| `llm_cost_usd_total` daily | < daily cap; alert at 50%, 80%, 100% of cap. |

## Alert catalogue (initial)

Alerts are sourced from metrics in `metrics.md`. Each alert MUST carry `severity`, `service`, `owner`, `runbook_url` labels.

### Severity definitions

- **P1** — customer-facing outage or imminent material cost overrun. Page on-call.
- **P2** — degraded experience or SLO burn risk. Notify channel, no page.
- **P3** — anomaly worth attention next business day. Ticket.

### Latency / errors

| Name | Condition | Severity |
|---|---|---|
| AgentAPI_5xx_high | `rate(http_request_errors_total{service="agent-api", status_class="5xx"}[5m]) / rate(http_requests_total[5m]) > 0.02` for 10m | P1 |
| AgentAPI_FirstToken_breach | `histogram_quantile(0.95, sse_first_token_seconds) > 3` for 15m | P2 |
| AgentAPI_TurnLatency_breach | P95 `agent.turn` > 12s for 15m | P2 |
| SSE_Stream_Failures | `rate(sse_stream_errors_total[5m]) > 0.05 * rate(sse_streams_active[5m])` | P2 |

### MCP / Catalog

| Name | Condition | Severity |
|---|---|---|
| MCP_Tool_ErrorRate | per-tool error rate > 5% for 10m | P1 if `catalog.search` or `catalog.quote`; else P2 |
| MCP_AuthzDenied_Spike | `rate(mcp_tool_authz_denied_total[5m])` > 3× 1h baseline | P2 (possible abuse or regression) |
| Catalog_Staleness | `catalog_freshness_seconds{entity="hotel"} > 86400` | P2 |
| Provider_Failures | provider `5xx` rate > 10% for 10m | P1 (degrade gracefully per QA "Reliability") |

### LLM / RAG

| Name | Condition | Severity |
|---|---|---|
| LLM_ErrorRate_High | per-model error rate > 5% for 10m | P1 |
| LLM_Latency_Breach | per-purpose P95 latency > target × 1.5 for 15m | P2 |
| LLM_TokenAnomaly | `llm_tokens_total` 5m rate > 3σ over 7d baseline | P2 |
| RAG_LowConfidence_Spike | `rag_low_confidence_total` rate > 25% of retrievals for 30m | P3 |
| LLM_Cost_Daily_50/80/100 | daily `llm_cost_usd_total` ≥ 50/80/100% of cap | P3 / P2 / P1 |
| LLM_Conversation_HugeSpend | a single conversation `cost_usd_estimate > 10× p99` | P1 |
| LLM_Budget_Cutoff_Spike | `rate(llm_budget_actions_total{action="cutoff"}[10m])` above baseline | P2 |

### Queue / ingestion

| Name | Condition | Severity |
|---|---|---|
| Rabbit_QueueDepth_Backlog | `rabbitmq_queue_depth > threshold` for 15m | P2 |
| Celery_TaskFailures | per-task failure rate > 5% for 15m | P2 |
| Ingestion_Stale | no successful ingestion run for `> N` hours | P2 |

### Infra (USE)

| Name | Condition | Severity |
|---|---|---|
| PG_Connection_Saturation | `pg_connection_wait_seconds` P95 > 100ms for 10m | P2 |
| Redis_HitRatio_Drop | `redis_hit_ratio` drops > 20% absolute vs. 1h baseline | P3 |
| Exceptions_Burst | Sentry `exceptions_captured_total` 5m rate > 3× baseline | P2 |

## Routing (proposal)

- All P1 → on-call rotation (PagerDuty/Opsgenie/equivalent).
- P2 → engineering channel + ticket.
- P3 → ticket only.
- Cost alerts CC a finance/product owner (TBD).
- Owner labels on alerts:
  - `service=agent-api` → backend engineering on-call.
  - `service=travel-catalog` → backend engineering on-call.
  - `service=chat-widget` → frontend lead (no page; ticket).
  - `service=data-ingestion` → data engineering on-call.

## Burn-rate alerts (for the SLOs above)

Use multi-window burn-rate (e.g., 2% budget burnt in 1h AND 5% in 6h) for chat availability and first-token-latency SLOs. Single-threshold alerts are noisy at this scale.

## Runbooks (placeholder)

Each alert above needs a runbook with: customer impact, dashboard link, diagnosis steps, mitigation steps, rollback. Runbook authoring is a follow-up after SLOs are accepted.
