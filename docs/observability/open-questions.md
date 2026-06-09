# Open Questions

Status: Open. Each question blocks a downstream concrete decision. Owner column = who should resolve.

## Vendor / stack

| # | Question | Why it matters | Owner |
|---|---|---|---|
| V1 | Which metrics backend: AWS Managed Prometheus, Grafana Cloud, self-hosted Prometheus, or CloudWatch Metrics? | Drives cardinality limits + cost; affects label strategy. | Tech lead + ops |
| V2 | Which log backend: Loki, OpenSearch, CloudWatch Logs, or vendor SaaS (Datadog/New Relic)? | Drives retention cost and PII handling story. | Tech lead + ops |
| V3 | Which trace backend: Tempo, Jaeger, AWS X-Ray, or vendor SaaS? | Tail-based sampling support varies; affects `tracing.md` sampling. | Tech lead |
| V4 | Exception capture vendor (Sentry / Bugsnag / Rollbar / none)? | Grouping is hard to replace with logs. | Tech lead |
| V5 | Dashboards in Grafana or CloudWatch? | Sets a single place for cross-pillar visualization. | Ops |
| V6 | Single OTel Collector deployment model (sidecar, daemonset, central gateway)? | Operational ownership. | Ops |

## Privacy / data handling

| # | Question | Owner |
|---|---|---|
| P1 | Consent workflow for storing conversation text — opt-in, opt-out, regional defaults? | Product + legal |
| P2 | Retention period for the conversation store (raw user text). | Product + legal |
| P3 | Retention windows for operational logs / cost ledger / traces — see proposals in `logging.md`. | Ops + finance |
| P4 | Are IP address and user-agent stored? In logs, in conversation store, or only in security audit? | Security |
| P5 | Allowed PII fields in extracted trip intent (e.g., passport for visa flow) — and where they live. | Product + legal |
| P6 | What hashing/salting scheme for `anonymous_session_id` rotation? | Security |

## Cost controls

| # | Question | Owner |
|---|---|---|
| C1 | Per-conversation warn/fallback/cutoff thresholds (USD). | Product + finance |
| C2 | Per-turn hard cap (USD). | Product |
| C3 | Daily global cap per env. | Finance |
| C4 | Per-user daily cap (authenticated vs. anonymous). | Product |
| C5 | Model swap mapping per purpose (flagship → cheaper model). | Tech lead |
| C6 | Whether `CUTOFF` notifies the customer or silently hands off. | Product + UX |
| C7 | LLM provider(s) + model SKUs (still open in ADR-0001). | Tech lead |
| C8 | Source of truth for model price table; cadence of refresh. | Finance + tech lead |

## SLOs / alerting

| # | Question | Owner |
|---|---|---|
| S1 | First-token latency target (proposed P95 < 3s) — accept or revise? | Product |
| S2 | Chat availability SLO target (proposed 99.5%). | Product + ops |
| S3 | Who is on-call? Pager rotation, escalation, secondary. | Eng manager |
| S4 | Alerting tool (PagerDuty / Opsgenie / Slack-only / other). | Ops |
| S5 | Where do runbooks live? (Confluence, repo `docs/runbooks/`, wiki?) | Ops |
| S6 | Dashboard ownership: who builds, who maintains, who reviews quarterly. | Eng manager + ops |
| S7 | Maintenance window definition for availability SLO exclusion. | Ops |

## Tracing scope

| # | Question | Owner |
|---|---|---|
| T1 | Browser-side tracing — ship at all in MVP or skip? | Frontend lead |
| T2 | Trace context field name reserved on the MCP envelope (TA-002 dependency). | TA-002 owner |
| T3 | Whether async Celery jobs are linked back to conversation traces or kept isolated. | Data eng |

## Ownership and cost-of-the-system itself

| # | Question | Owner |
|---|---|---|
| O1 | Who pays for the observability stack budget? | Finance |
| O2 | Quarterly review of metric cardinality + log volume — who runs it? | Ops |
| O3 | Quarterly review of SLOs vs. actual — who runs it? | Eng manager |
| O4 | When does the conversation store retention policy get its first legal review? | Legal |

## Dependencies on other work items

- TA-002 must finalize: observability metadata fields (`conversation_id`, `turn_id`, `tool_call_id`, `llm_call_id`), MCP envelope trace-context field, and the `llm_usage_event` / `mcp_call_event` ledger schemas referenced here.
- TA-003 (Agent API skeleton) must wire OTel SDK + log shape + ledger writes per these docs.
- TA-004 (Travel Catalog skeleton) must wire OTel SDK + MCP server-side spans + `mcp_call_event` writes.
- TA-005 (Chat Widget skeleton) must propagate `traceparent` and carry `conversation_id` / `turn_id` on every request.
- TA-006 (Data Ingestion) must wire Celery instrumentation + `catalog_freshness_seconds` gauge.
- TA-011 (Security) decides what additional security/audit logs are needed beyond this design.
