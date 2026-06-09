# IRIX Hotels integration — failure-mode matrix (TA-006 track B)

Rows = endpoint × failure type. Cell = policy the
`travel_catalog.integrations.irix` adapter applies. Mirrors the format
of `data-ingestion/docs/failure-modes.md` so the two adapters stay
auditable side-by-side.

| Endpoint                          | auth (401)                  | rate limit (429)                                  | transient 5xx                                | network error                              | malformed body                                  | supplier timeout / empty                    |
|-----------------------------------|-----------------------------|---------------------------------------------------|----------------------------------------------|--------------------------------------------|-------------------------------------------------|---------------------------------------------|
| `POST oauth2/token`               | raise `IrixAuthError` (creds wrong — no retry) | — (no retry; surfaces immediately)           | raise `IrixAuthError`                        | raise `IrixAuthError`                       | raise `IrixAuthError`                            | n/a                                         |
| `POST /hotels/v1/search/sync`     | invalidate cached token + retry (tenacity, ≤5) | honour `Retry-After` (capped 30s), retry (≤5)   | retry exp-backoff (1s..30s, ≤5)              | wrap `IrixTransientError`, retry (≤5)       | raise `IrixTransientError` once, then bubble    | `ShortlistResponse.no_availability` populated |
| `POST /hotels/v1/search/start`    | invalidate token + retry    | honour `Retry-After`, retry                       | retry exp-backoff (≤5)                       | retry (≤5) then bubble                      | raise — caller should surface as 502            | n/a (returns handle even with 0 hotels)      |
| `GET /hotels/v1/search/progress`  | invalidate token + retry    | honour `Retry-After`, retry                       | retry exp-backoff (≤5)                       | retry (≤5) then bubble                      | raise once → caller treats handle as `failed`   | returns `status="running"`, progress unchanged |
| `GET /hotels/v1/search/results/{srk}` | invalidate token + retry | honour `Retry-After`, retry                       | retry exp-backoff (≤5)                       | retry (≤5) then bubble                      | raise — caller surfaces as 502                  | returns `SearchPage(offers=[], has_more=False)` |

## Notes

- **401 Unauthorized**: the client wipes the cached OAuth token and
  re-raises `IrixTransientError`. The tenacity retry then re-fetches a
  fresh token and retries the call. Repeated 401s past the 5-attempt
  budget bubble out as `IrixTransientError` — the MCP layer maps this to
  a tool-call failure so the agent can offer to retry.
- **429 Rate-limited**: when the response carries `Retry-After`, the
  client sleeps (capped at 30 seconds) before re-raising
  `IrixTransientError` for tenacity to retry. The IRIX rate-limit
  bucket is `hotels-search-limiter` — shared across the search APIs, so
  a single hot search can throttle the whole search surface for this
  process.
- **Transient 5xx**: tenacity retries with exponential backoff
  (1s base, capped at 30s, max 5 attempts). 5xx beyond the budget
  bubbles out — the catalog returns a 502-ish error to the MCP caller
  rather than silently retrying forever.
- **Network errors**: wrapped as `IrixTransientError`. Same retry policy
  as 5xx.
- **Malformed body**: a non-JSON response is treated as transient — IRIX
  edge caches occasionally serve HTML during deploys. One retry usually
  recovers. A persistent malformed body raises out and the caller logs +
  surfaces as a 502.
- **Supplier timeout / empty payload**: IRIX honours the `timeout`
  request field per call. A timed-out supplier produces hotels with
  empty `offers: []` arrays — the normalize layer surfaces those into
  `ShortlistResponse.no_availability` (sync) or simply omits them from
  the `SearchPage` (async). The handle/srk remains valid; the caller
  can re-poll or re-query with broader filters.

## Surface boundaries

- **Supplier identity** (`offer.system.code`, `offer.system.alias`,
  package tokens, srk) stays inside `provider_meta_raw` on
  `NormalizedOffer`. The MCP tools layer strips this via
  `_strip_provider_secrets` in `apps/mcp_tools/services.py` before
  returning to the agent (see open question 1 in the task notes — we may
  want a defense-in-depth pass at the integration boundary too).
- **JWT tokens** (`tokens.progress`, `tokens.results`) live inside
  `SearchRunHandle.provider_tokens` and never appear in payloads the
  agent sees. Agent A persists these in catalog DB rows; the integration
  does not own that storage.

## DLQ / dead-letter

Unlike the ingestion adapter, the request-path adapter has no DLQ — a
failed search just fails the user-visible tool call. Repeated failures
should be visible through the structlog events emitted by the client
(`irix.hotels.retry`, `irix.hotels.token.fetch`) once OTel wiring lands
in TA-010.
