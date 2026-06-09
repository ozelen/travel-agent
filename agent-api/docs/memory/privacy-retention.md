# Privacy, Consent, and Retention

Status: **Design proposal under TA-016.** Authoritative policy belongs to **TA-011 Security And Authorization Model** — this doc surfaces the memory hooks and defers all numeric windows and final consent semantics to TA-011.

Owner: TA-016 specifies the memory-level hooks; TA-011 locks the policy values.

## PII inventory by storage location

### Redis (`db 0`)

| Field family | Carrier key | PII risk | Mitigation |
| --- | --- | --- | --- |
| Customer name, email, phone, DOB, home location, loyalty | `conv:{id}:customer_profile_working` | High (identity + contact) | TTL ≤ 24h sliding; conversation-scoped; never written without an active `store_profile` consent. |
| User message verbatim text | `conv:{id}:turns_window` (last N) | High (free-text PII) | TTL ≤ 24h sliding; trimmed to last N on every push. Raw text persists in Postgres `message_content` under its own retention window. |
| Extracted trip-intent slots | `conv:{id}:intent_draft` | Low–medium (locations, dates, budget) | TTL ≤ 24h sliding. |
| Rolling summary text | `conv:{id}:summary_cache` | Medium (may contain quoted user content) | TTL ≤ 24h. Summarizer policy (`summarization.md`) forbids including PII beyond what is in `customer_profile_working`. |
| Idempotency keys | `conv:{id}:idemp:*` | None (opaque tokens) | 10-min TTL. |
| Session lock holders | `conv:{id}:session_lock` | None | 60s TTL. |

### Postgres `agent_db`

| Table | PII risk | Notes |
| --- | --- | --- |
| `agent.conversation` | Low (metadata + opaque `customer_ref`) | |
| `agent.turn` | Low (metadata, sequence, latency, token counts) | |
| `agent.message_content.raw_text` | **High** (free-text PII bearing) | Subject to the shortest retention window. Field is nullable so we can scrub without losing the turn metadata. |
| `agent.message_content.normalized_text_en` | High (English projection of raw text) | Same retention class as `raw_text`. |
| `agent.extracted_fact_row.value_jsonb` | Medium–high (slot values include names, emails, dates) | Retention tied to the conversation; values for `target_aggregate='customer_profile'` slots are also gated by consent at writeback time. |
| `agent.rolling_summary.text_jsonb` | Medium (curated text; PII filtered by policy) | |
| `agent.conversation_summary` | Medium (curated terminal summary) | Retained longer than raw content for analytics / human-agent UI. |
| `agent.llm_usage_event` | Low (metadata only — token + cost counters, model, latency) | Long retention OK. |
| `agent.mcp_call_event` | Low (audit args may include destinations, dates — none of the body PII) | Long retention OK. |
| `agent.customer_profile_snapshot.payload_jsonb` | **High** (full identity + preferences) | Refreshable from Catalog; we may evict the local cache without losing the authoritative copy. |
| `agent.consent_grant` | Medium (records who consented to what) | **Longest retention.** Legal record. |

### Outbound to Catalog

Profile updates flow over the MCP write tool per `customer-profile-sync.md`. Once written, Catalog owns the retention policy on its side. Agent API's writeback log is `mcp_call_event`.

## Consent scopes and what they gate

Cites `customer_profile.v1#/$defs/ConsentScope`. Each scope ties to specific memory operations:

| Scope | Gates |
| --- | --- |
| `store_profile` | Writing `customer_profile.*` slots back to Catalog. Storing `extracted_fact_row` with `target_aggregate='customer_profile'` for longer than the conversation lifetime. Storing the local `customer_profile_snapshot` for this customer beyond the active conversation. |
| `store_conversation` | Retaining `message_content.raw_text` and `message_content.normalized_text_en` after the conversation closes. Without it: scrub raw text at close, keep only structural metadata + summaries. |
| `llm_processing` | Sending user content to the LLM provider at all. Without it: Agent API refuses to process the conversation. (Strictly enforced at the chat node, not in memory — but storage decisions follow.) |
| `share_with_human_agent` | Allows surfacing `conversation_summary.v1` and prior context to the human-agent UI. Without it: human-agent UI shows only the live turn. |
| `marketing` | Independent of memory; consumed by other systems. |

### Default posture

- All scopes default to **not granted** (deny by default).
- The widget collects consent at conversation start; grants are written to `consent_grant` with `source='conversation'`.
- The MVP requirement: the chat cannot proceed without `llm_processing`. The other scopes are optional; the policy degrades.

## Retention windows

**All numeric values below are proposals, locked by TA-011.**

| Storage | Default window | Notes |
| --- | --- | --- |
| `message_content.raw_text` (with `store_conversation=true`) | **90 days** (proposal) | Then scrub: set `raw_text=null`, `redaction_applied=true`, `redaction_reason='retention_window'`, keep the `turn` row. |
| `message_content.normalized_text_en` (with `store_conversation=true`) | **90 days** (proposal) | Same scrub. |
| `message_content.*` (without `store_conversation`) | Scrub at conversation close. | Keep `turn` metadata for analytics. |
| `extracted_fact_row.value_jsonb` (target=`trip_intent`) | Tied to the conversation's lifetime — deleted with the conversation. | Default conversation lifetime: TBD per TA-011. |
| `extracted_fact_row.value_jsonb` (target=`customer_profile`, with `store_profile=true`) | Survives the conversation; deleted on customer deletion. | |
| `rolling_summary` | Same as conversation (cascade-deleted). | |
| `conversation_summary` | Longer than conversation content; **proposed 2 years** for analytics + human-agent reference. | Survives the deletion of `message_content` (does not survive conversation row deletion — cascade rule, see below). |
| `llm_usage_event` | **2 years** (proposal) for cost + finance audits. | Cascades with `conversation` today; TA-011 may require us to break the cascade so finance retains records. **Open question** — see `open-questions.md`. |
| `mcp_call_event` | **2 years** (proposal) for audit. | Same cascade-vs-survive question. |
| `customer_profile_snapshot` | Until customer deletion or 90 days of no activity. | Cache; can always re-fetch from Catalog. |
| `consent_grant` | **Indefinite** (legal record). | Withdrawn grants stay with `withdrawn_at` set; nothing is hard-deleted. |
| Redis keys | TTLs as in `short-term.md` (max 24h sliding). | |

## Deletion cascade

When a customer requests deletion ("right to be forgotten"):

### Agent API side

1. Identify all `conversation` rows by `customer_ref`.
2. For each:
   - `DELETE FROM agent.conversation WHERE id = ?` — cascades to `turn`, `message_content`, `extracted_fact_row`, `rolling_summary`, `conversation_summary`, `llm_usage_event`, `mcp_call_event`.
   - This is destructive and irreversible.
3. `DELETE FROM agent.customer_profile_snapshot WHERE customer_ref = ?`.
4. `consent_grant` rows: **do not hard-delete** by default. Mark `withdrawn_at = now()` for any still-active grant and retain the row. Rationale: we need to prove we had consent for any processing that already happened.
5. Drop all `conv:{any-matching-id}:*` Redis keys and `cust:{customer_ref}:*` Redis keys.
6. Emit an outbound MCP call (or event) to Catalog so it can mirror the deletion.

### Records that survive deletion

- `consent_grant` (legal record, withdrawn timestamp set).
- Any `llm_usage_event` / `mcp_call_event` rows the finance/audit policy requires to outlive the conversation — **only if TA-011 decides we break the cascade**. Default proposal here is to cascade. If broken, we will need a parallel table (e.g., `llm_usage_aggregate_anonymized`) for cost roll-ups.

### Cascade timing

- Synchronous deletion is the default.
- A queued / batch deletion (within 24h) is acceptable for non-MVP volume — TA-011 decides. Memory-side hook is the same: a single SQL transaction that cascades on `conversation` deletion.

## Consent withdrawal mid-life

When a customer withdraws a scope mid-conversation:

| Scope withdrawn | Memory effect |
| --- | --- |
| `store_conversation` | Mark `message_content.redaction_applied=true`, scrub `raw_text` and `normalized_text_en` for all turns in this conversation. Keep `turn` metadata. Live conversation may continue (LLM still works), but nothing more is persisted as raw text. New turns store no raw text. |
| `store_profile` | Stop the close-time writeback of profile slots. Drop any pending writeback that has not yet fired. The existing `customer_profile_snapshot` is **not** automatically evicted — Catalog is the authoritative store and Catalog enforces its own policy. We mark `is_stale=true` so the next read forces a refresh, which gives Catalog a chance to return a filtered profile. |
| `llm_processing` | Refuse further LLM work in this conversation. Conversation transitions to `abandoned`. Existing data follows the other scope rules. |
| `share_with_human_agent` | Mark `conversation_summary` row (if any) with a redaction flag; the human-agent UI must not display it. |
| `marketing` | No memory effect locally; propagated to Catalog / marketing. |

Open question (`open-questions.md`): does scrub-on-withdraw happen synchronously in the same turn, or queued? Default proposal: synchronous for `store_conversation`, queued (≤ 1h) for the rest.

## Redaction: storage vs logs

Two surfaces matter:

- **Storage:** the rules above apply to Postgres tables. Redis carries TTL'd copies and is not the durable surface.
- **Logs and traces:** raw user text MUST NOT appear in logs / traces by default. The contract for log redaction is owned by TA-010 (observability), which already has `cost-controls.md`; a sibling `logging.md` and `tracing.md` exist. From the memory side, we expose `message_content.raw_text` as the only place raw text legitimately lives — anyone (TA-003 implementation, TA-010 logging) reading from elsewhere is doing it wrong.

Open question deferred to TA-011 / TA-010 coordination: do we store raw text in `message_content.raw_text` **encrypted at rest** (column-level), or rely on disk-level encryption only?

## Memory-level hooks TA-011 must lock

- The numeric retention windows in the table above.
- Whether `llm_usage_event` and `mcp_call_event` survive customer deletion (cascade vs. break).
- The "scrub-on-withdraw" timing — sync vs queued — per scope.
- The encryption-at-rest decision for `message_content.raw_text`.
- Whether anonymous conversations have a shorter retention window than identified ones.
- The exact list of consent scopes (if TA-011 wants to split out a "sensitive PII" sub-scope for DOB / medical / accessibility / dietary).
- The data-residency rules (none today; if Catalog adds them, MCP writeback must respect them).

This doc is the surface; TA-011 lands the policy.
