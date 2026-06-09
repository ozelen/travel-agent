# Open Questions — Agent Memory Architecture

Status: **Open under TA-016.** Each question lists the proposal in this design, where it should land, and what we need to make a final call.

## 1. Retention windows — raw user text vs normalized vs metadata

- **Question:** What are the durable retention windows for `message_content.raw_text`, `message_content.normalized_text_en`, and the rest of `message_content` (metadata only)? Should anonymous conversations have a shorter window than identified ones?
- **Proposal in this design:** 90 days for `raw_text` and `normalized_text_en` (with `store_conversation` consent); scrub at conversation close without consent; metadata (`turn`, `latency_ms`, `token_usage_jsonb`) kept on the normal conversation lifetime.
- **Owner of decision:** **TA-011 Security And Authorization Model.**
- **What we need:** product + legal sign-off on the windows, and the anonymous-vs-identified split if any.

## 2. Vector / long-term semantic memory boundary

- **Question:** When and how does semantic memory across conversations enter the picture, and where does it live (Agent API, Catalog, a separate service)? Does it read from `conversation_summary` rows, from `message_content`, or from something we don't have yet?
- **Proposal in this design:** Not in scope for TA-016. No vector tables in `agent_db`. No embedding pipeline. The Postgres surfaces (`conversation_summary`, `rolling_summary`, `message_content`) are designed to be sources for a future RAG layer without schema changes.
- **Owner of decision:** **TA-008 RAG.**
- **What we need:** TA-008 to declare whether it reads from `agent_db` directly, via an MCP-style read tool, or via an async event that exports summaries to a vector store at conversation close.

## 3. Customer-profile sync mechanism — MCP write tool vs RabbitMQ event

- **Question:** Should profile writeback to Catalog be a synchronous MCP write tool call or an async RabbitMQ event?
- **Decision in this design:** **MCP write tool** (`catalog.update_customer_preferences`). Inbound staleness invalidation may still use a RabbitMQ event (Catalog → Agent API) per `customer-profile-sync.md`.
- **Status:** Decided here; needs ratification by **TA-007 Catalog MCP Tool Surface**.
- **What we need:** TA-007 confirms the tool name, the args shape, and the consent-assertion contract.

## 4. Trip-intent persistence when a customer abandons mid-conversation

- **Question:** When a `conversation` sits in `draft` status with no activity for 24h, do we hard-delete the `extracted_fact_row` set, archive it (no soft-delete column in the schema today), or keep it for N days?
- **Proposal in this design:** A background sweeper marks abandoned conversations as `abandoned` and writes a terminal `conversation_summary.v1` listing `missing_fields`. The conversation row stays for the normal retention window (90 days proposal). No hard delete on abandonment alone.
- **Owner of decision:** **TA-011** (retention windows) + product (UX of "your earlier draft is still here").
- **What we need:** product confirms whether returning customers see a "resume your draft" affordance — if yes, we need at least 7 days of intent persistence on abandoned conversations. If no, the policy here is sufficient.

## 5. Consent withdrawal cascade timing — sync vs queued

- **Question:** When a customer withdraws `store_conversation` or `store_profile` mid-life, do we scrub synchronously in the same turn, or queue a job that completes within an SLA (e.g., ≤ 1h, ≤ 24h)?
- **Proposal in this design:** Synchronous for `store_conversation` (must-stop-writing-raw-text is a clean cut); queued for `store_profile` (Catalog-side mirror + local snapshot eviction within 1h).
- **Owner of decision:** **TA-011.**
- **What we need:** TA-011 confirms the SLAs and whether sync is mandatory.

## 6. Redaction in logs vs in storage

- **Question:** Is raw user text allowed to appear in trace spans or structured logs (with PII filters), or is the rule "raw text only in `message_content.raw_text`, nowhere else"?
- **Proposal in this design:** Strict: raw text only in `message_content.raw_text`. Logs and traces use turn-id references, never raw content.
- **Owner of decision:** **TA-011** (policy) + **TA-010** (implementation in observability pipeline).
- **What we need:** Joint sign-off so the TA-010 logging spec and the TA-016 memory spec agree.

## 7. Encryption at rest for `message_content.raw_text`

- **Question:** Column-level encryption (pgcrypto / app-side) for `message_content.raw_text` and `normalized_text_en`, or disk-level encryption only?
- **Proposal in this design:** Disk-level for MVP. Column-level adds key-management complexity and breaks ad-hoc queries.
- **Owner of decision:** **TA-011.**
- **What we need:** legal/security input — column-level may be required for some jurisdictions; if so, TA-011 names the columns.

## 8. Do `llm_usage_event` and `mcp_call_event` survive customer deletion?

- **Question:** On a "right to be forgotten" cascade, do the cost ledger and tool-call audit rows go with the conversation, or are they retained (anonymized) for finance + audit?
- **Proposal in this design:** Cascade-delete by default (the schema sketch in `durable.md` uses `ON DELETE CASCADE`). If finance requires retention, we add `*_aggregate_anonymized` tables and switch the cascade to a "copy-then-delete" pattern.
- **Owner of decision:** **TA-011** + finance.
- **What we need:** finance confirms whether per-conversation cost is retrievable post-deletion or only aggregated.

## 9. Cross-device same-customer resume UX

- **Question:** A customer opens chat on phone, then desktop. Do we offer "resume your earlier conversation" or always start fresh? Memory has the data either way; the UX shapes which path we light up.
- **Proposal in this design:** Memory does not assume either. The widget chooses. `cust:{customer_ref}:active_conversations` in Redis exposes whether a live session exists.
- **Owner of decision:** Widget UX (parallel team) + product.
- **What we need:** product call on the UX. No memory schema impact either way.

## 10. Account merge (anonymous → identified after the fact)

- **Question:** Can a fully-anonymous conversation be back-attributed to a customer once they self-identify in a later session?
- **Proposal in this design:** Not supported. `conversation.customer_ref` is mutable only **during** the conversation (anonymous → identified mid-life). Once the conversation closes with `customer_ref=null`, it stays anonymous.
- **Owner of decision:** product + TA-011.
- **What we need:** product call on whether merge is required. If yes, this is a TA-016 follow-up: add a `customer_account_merge` operation that updates `customer_ref` on closed conversations under audit.

## 11. Sentiment-shift summarization trigger

- **Question:** Should the rolling-summary policy add a trigger for sentiment shifts (e.g., `positive → frustrated`) even when no other threshold fires?
- **Proposal in this design:** Not in MVP. The 6 goldens do not require it; GC-006 captures the sentiment shift via the forced-at-close trigger. Adding the trigger costs an extra summarizer LLM call.
- **Owner of decision:** TA-013 (goldens) feedback + product.
- **What we need:** if future goldens add long-running frustration scenarios, revisit.

## 12. `consent_grant` location — `agent_db` or shared identity service

- **Question:** Does `consent_grant` belong in `agent_db` (where the conversation hears the grant) or in a shared identity service / Catalog?
- **Proposal in this design:** `agent_db` is the system of record because the wire event lands here. Catalog can mirror via the same MCP-write-or-event path used for profile writeback.
- **Owner of decision:** **TA-011** + TA-007.
- **What we need:** confirmation that Catalog can mirror without becoming a competing source of truth.
