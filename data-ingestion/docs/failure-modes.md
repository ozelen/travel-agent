# Failure-mode matrix (TA-006 + TA-014)

Rows = endpoint × failure type. Cell = policy.

| Endpoint                  | auth (401)               | rate limit (429)              | transient 5xx                 | malformed payload                | empty result        |
|---------------------------|--------------------------|-------------------------------|-------------------------------|----------------------------------|---------------------|
| `oauth2/token`            | DLQ + alert (creds wrong)| retry w/ jittered backoff (max 5) | retry exp-backoff (max 5) | DLQ — schema breach              | DLQ — provider down |
| `/mapping/v1/countries`   | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn |
| `/mapping/v1/nationalities` | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn |
| `/mapping/v1/languages`   | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn |
| `/mapping/v1/cities`      | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn |
| `/mapping/v1/locations`   | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn |
| `/mapping/v1/regions`     | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn (currently always empty in probe) |
| `/mapping/v1/airlines`    | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn |
| `/mapping/v1/hotels`      | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | skip record + log; DLQ if all fail | success, write 0 + log warn |
| `/mapping/v1/hotels/{id}/details` (TODO) | as above       | as above                          | as above                  | skip detail + retain master row  | skip + log         |
| Mapping Archive (TODO)    | invalidate token + retry | wait `Retry-After`, retry (max 5) | retry exp-backoff (max 5) | DLQ — corrupt archive            | DLQ — provider down |

## Notes

- **Auth (401)**: client invalidates the cached token and raises
  `IrixTransientError`, which the task runner retries. Repeated 401s
  beyond max retries land in the DLQ — operator should rotate
  credentials in Parameter Store / Secrets Manager.
- **Rate limit (429)**: `IrixClient` honours `Retry-After` (capped at
  30s) before re-raising. Beyond max retries → DLQ. Real-IRIX uses the
  `mapping-limiter` bucket which is shared across every Mapping
  endpoint — backoff on one path slows the whole adapter, which is the
  correct behaviour.
- **Transient 5xx**: standard exponential backoff (1s–30s) via
  `tenacity`, then Celery-level retry, then DLQ.
- **Malformed payload**: per-record skip preserves the rest of the
  batch. If every record fails validation, the loader writes 0 rows and
  the task raises so it lands in DLQ — that signals a contract drift.
- **Empty result**: succeeds with `written=0` and logs a warning.
  Persistent empty results across runs are an observability concern (TA-010)
  rather than a DLQ event. Regions is currently always empty in the
  real-IRIX probe — that's a known-empty result, not a failure.

## DLQ payload

```json
{
  "provider": "irix",
  "concern": "countries",
  "payload": {},
  "error": "IrixAuthError: 401 ...",
  "occurred_at": "2026-06-04T03:15:00Z"
}
```
