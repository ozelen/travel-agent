# Open Questions — TA-002 Shared Contracts

Status: open. Each item blocks promoting the proposal from `proposal` to `adopted`.

## 1. Required vs. optional fields

The TripIntent schema currently treats every slot as optional and tracks gaps via `missing_required_fields`. The conversation-design questions in `questions.md` (Conversation Design §1, §2, §4) need answers before we can lock what is required.

- Q1.1 What is the **minimum field set** before the bot may generate a `ConversationSummary`? Working assumption: `route.destination`, `dates`, `travelers` (≥1), `budget` with currency.
- Q1.2 Are any fields **mandatory before handoff** even if the user explicitly opts out of providing them? E.g. follow-up channel.
- Q1.3 How should we treat **hard constraints** vs. **preferences** in TripIntent? Currently `TripConstraints` is a free-form set of lists; should each constraint type get a typed schema and validation?
- Q1.4 Should `missing_required_fields` be computed server-side from a policy file, or stored explicitly on the document? Implication for caching and replay.

## 2. PII, consent, and retention

- Q2.1 What PII may CustomerProfile store at all? Current schema includes `email`, `phone_e164`, `date_of_birth`, `home_city` — all PII. Are any disallowed before consent? (Data And Profile §3.)
- Q2.2 Does the system require **opt-in consent** before persisting *any* CustomerProfile fields, or only marketing-related ones? (Data And Profile §4.) Current schema models per-scope consent (`ConsentScope`) — needs business policy to map slots → required scopes.
- Q2.3 Retention windows per PII field? (Data And Profile §3.) Schema supports `redacted` flag + `redacted_at` but does not encode retention TTL — likely better at storage layer, but needs confirmation.
- Q2.4 What redaction is required before sending conversation text to LLM providers? (Security And Compliance §6.) Affects whether `MessageContent.text` should ever carry raw PII or always a redacted form, and whether we need a parallel `redacted_text` field.
- Q2.5 Should `loyalty_memberships[].member_id_masked` policy (last-4 only) be enforced in the schema (validator) or by storage layer?
- Q2.6 Right-to-deletion: does the customer's deletion request cascade to ConversationEvent and ConversationSummary, or only to CustomerProfile? Affects whether we need foreign-key-like soft references vs. embedded copies.

## 3. Multilingual handling

- Q3.1 Confirmed approach: **store original + normalized**. Original utterance text lives on `Language.original_text` (per-fact) and on `MessageContent` (per message); slot values are normalized to a single canonical language. Is `en` the right default, or should the canonical language be configurable per tenant?
- Q3.2 For `TripPreferences.activity_interests` (free-text list), do we store the user's original strings, normalized tags from a controlled vocabulary, or both? Catalog search relies on the normalized form.
- Q3.3 `ConversationSummary.recap_text` is generated in a configured language. Do we need to also store the *user's* language recap (e.g. for the customer email follow-up)?
- Q3.4 Which languages are in scope at launch? (LLM And AI Providers §6.) Affects which BCP-47 tags must be supported in the detection enum (currently free-form strings).

## 4. Provider data leakage risk

- Q4.1 `CatalogOffer.provider_meta` is documented as opaque to consumers outside Travel Catalog. Should we enforce this with a separate `ExternalCatalogOffer` view that strips `provider_meta` before crossing the Agent API → Chat Widget boundary?
- Q4.2 `CatalogOffer.extras` and `CatalogSearchResponse.extras` are free-form dicts. Risk that provider-specific fields leak through. Proposal: drop `extras` entirely from external views; keep only on the Catalog-internal record.
- Q4.3 `HotelOffer.image_urls` may point to provider-hosted CDNs and reveal the provider via URL. Acceptable, or do we need a Catalog-proxied URL?
- Q4.4 `FlightSegment.carrier` and `flight_number` are unavoidably provider-shaped. That is intentional — they are IATA standard, not provider-proprietary — but should be reviewed once a provider is chosen.

## 5. Confidence and provenance edge cases

- Q5.1 Should `ExtractedFact.confidence` be a single scalar, or split into `extraction_confidence` (how sure the extractor is about the value) and `understanding_confidence` (how sure we are the user meant what we think)? Current schema uses one scalar.
- Q5.2 What is the **low-confidence threshold** below which the bot must re-ask? Should that threshold live on the schema as a constant, or be configured per-field?
- Q5.3 Should `Provenance.tool_call_id` be required when `source = "catalog"` or `"provider"`? Currently optional.
- Q5.4 How do we represent **conflicting facts** across turns? Currently `superseded_by` points forward in time, but we don't model the conflict itself.

## 6. Versioning and backward compatibility

- Q6.1 What is the deprecation window for a `.vN` after `.vN+1` ships? (One release? One quarter?)
- Q6.2 Where is the canonical published JSON Schema URL hosted? (TA-001 owns the answer; the `$id` host in this proposal is illustrative.)
- Q6.3 Should we publish a single bundled schema (one file with all `$defs`) for consumers who prefer monolithic schemas? Currently we split per family.
- Q6.4 Do we need a generated TypeScript types package for the Chat Widget, or will the widget hand-write its types? Affects whether JSON Schema is source-of-truth or a derived artifact.

## 7. Observability scope on contracts

- Q7.1 `TurnObservability` overlaps with what TA-010 will publish from the observability pipeline. Should it live on the contract surface at all, or be purely an internal aggregate? Current proposal: keep on contracts because Human Agent UI consumes it directly.
- Q7.2 `cost_usd` is pre-computed and optional. Do we want the schema to mandate it for production traffic (validator), or accept it as best-effort?
- Q7.3 Should `TokenUsage` include `tokens_per_second` / latency, or keep latency only on the enclosing event/tool-call record? Current proposal: latency lives on the enclosing record.

## 8. MCP tool call audit

- Q8.1 Is `audit_id` distinct from `trace_id`, or should we collapse to one? Current proposal: keep both — `audit_id` is application-level, `trace_id` is OpenTelemetry-level.
- Q8.2 Should the schema enforce `result_summary` size limits to prevent the audit table from bloating with full Catalog results?
- Q8.3 Auth model is still open (ADR-0001 Open Questions, last bullet). `AuthPrincipal.principal_kind = "customer"` assumes we ever pass a customer principal through MCP — which depends on the Catalog auth model.

## 9. Cross-references not yet validated

These references will need to be exercised once consuming services exist:

- TripIntent.budget.currency ↔ CustomerProfile.preferences.preferred_currency — do we auto-fill, prompt, or fail when they conflict?
- CustomerProfile.accessibility_needs ↔ TripIntent.constraints.accessibility — do trip constraints inherit from profile by default?
- ConversationSummary.handoff_reason ↔ TripIntent.status — `handed_off` status should always co-exist with a populated handoff reason; not yet enforced by schema.
