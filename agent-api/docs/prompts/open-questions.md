# Open Questions — Agent System Prompts (TA-015)

Unresolved questions that block adoption of this prompt set. Each is owned by either Product, Engineering, or a downstream client of the prompts. The TA-013 eval gate cannot be fully calibrated until these are decided.

## 1. Persona voice — warm vs. neutral

**Question.** Should the assistant's default voice be **warm** ("Sounds fun — where would you like to go?") or **neutral** ("Where would you like to go?")?

**Current draft.** Neutral-leaning, mildly warm. No "I'd love to" / "Absolutely!" — these are explicitly anti-patterns in `orchestrator.system.v1`.

**Why it's open.** Travel-industry brand voice varies widely. A boutique high-touch agency wants warmer; a corporate-travel arm wants more clipped. The MVP brief does not state a preference.

**Owner.** Product.

**Impact if undecided.** Eval scoring on "tone alignment" is subjective; TA-013 cannot set a passing threshold for the dimension yet.

## 2. Brand alignment — generic vs. client-specific override

**Question.** Tour Agent is a multi-tenant template. Do we ship the prompts as written here (generic) and let each client deployment override specific strings via a thin override layer, or do we fork prompts per client?

**Current draft.** Generic. `{{ assistant_name }}` is the one configurable surface. The README explicitly says "No client-specific brand strings in this version".

**Why it's open.** Some clients will want substantive deviations (formality, refusal-scope sharpness, multilingual posture, regional currency defaults). A small override layer is light; a full fork is operationally heavy but more flexible.

**Owner.** Engineering + Product jointly.

**Impact if undecided.** Whether TA-003 needs a `PromptOverrides` config object or not.

**Proposed structure if we go with overrides.** A YAML override per client:
```
assistant_name: "Acme Travel Assistant"
warmth_level: "high" | "neutral" | "clipped"
default_currency: "AED"
default_response_language: "ar"
refusal_strictness: "strict" | "moderate" | "lenient"
forbidden_topics: ["politics", "religion-detail"]  # additive on top of base
```

## 3. Refusal scope — how strict on travel-adjacent topics

**Question.** Where exactly is the line for `R-OUT-OF-SCOPE`?

Specifics that are unresolved:

- **Visa rules** — Currently refuse and offer handoff. Should we instead allow a sourced answer through `retrieve_policy_context` IF the knowledge base has the rule, OR keep blanket refusal? (Visa rules change frequently and getting them wrong is a real harm — current draft errs strict.)
- **Travel insurance** — Currently refuse. Allow a sourced product description (no recommendation), or keep blanket refusal?
- **Currency conversion** — Currently the assistant does not silently convert currencies. But "roughly how much is 8000 AED in USD" is a reasonable casual question. Allow with a "rough estimate, not for booking" disclaimer, or refuse and offer handoff?
- **Weather forecasts** — Currently route to `get_destination_details` (curated norms). Live forecasts are out of scope. Confirm?
- **Political / safety advisories** — Currently refuse with handoff. Confirm?

**Current draft.** Strict on all of the above.

**Why it's open.** Product hasn't weighed in on the customer-friction vs. liability trade-off. The eval pack (TA-013) has no scenario for any of these yet.

**Owner.** Product + Legal sign-off.

**Impact if undecided.** Several refusal patterns in `refusals.md` are wider than they need to be (or narrower than they should be).

## 4. Summary length policy — token cap on `recap_text`

**Question.** What is the maximum acceptable `conversation_summary.v1.recap_text` length?

**Current draft.** 3–6 short sentences. No hard token cap.

**Why it's open.** Human-agent UI display constraints matter. A recap that's too long doesn't get read; a recap that's too short loses context that the agent needs.

**Constraints to weigh.**
- The recap is the only thing a human agent reads before picking up a handoff.
- The recap is also surfaced in the chat widget at end-of-conversation.
- Translation overhead: a recap generated in English and translated to RTL languages can grow ~30%.

**Owner.** Product + Human Agent UI lead.

**Impact if undecided.** `nodes/summarize.v1.md` doesn't have a strict character / token cap; TA-013 can't enforce one.

## 5. Proactive handoff threshold — when does the assistant offer a human?

**Question.** What's the trigger?

**Currently proposed (in `orchestrator.system.v1`).** Proactive handoff triggers: two consecutive frustrated turns, three consecutive clarifications that failed to land, a tool failure path with no recovery, or any safety-relevant request out of scope.

**What's not decided.**
- Two consecutive frustrated turns — is that the right count? Maybe one is enough if sentiment is `frustrated` at confidence > 0.8?
- Three failed clarifications — should this be two? Should it depend on which field?
- Should a single `R-PROVIDER-FAILED` trigger an offer, or only after retry exhausted?
- Should we offer handoff proactively for `urgency = "critical"` even if the assistant could handle it?

**Owner.** Product, after first round of eval results.

**Impact if undecided.** `nodes/handoff.v1.md` has the wording right but the trigger thresholds are placeholder.

## 6. Multilingual launch coverage

**Question.** Which languages are launch-supported in `multilingual.md`?

**Current draft.** Implies broad detection (BCP-47), explicitly handles RTL, treats `en` as the normalization target. Does not name a closed list.

**Why it's open.** Detection works on many languages; quality of extraction and refusal wording does not. Each supported language ideally has a verified refusal-pattern translation in `refusals.md` — currently only EN, Arabic, Russian, Hebrew, Spanish are sampled.

**Owner.** Product + Linguistics QA.

**Impact if undecided.** Eval pack (TA-013) currently only exercises English. Multilingual golden conversations are a TA-013 follow-up wave.

## 7. Translation of retrieved policy passages

**Question.** When the policy doc is in English and the traveler is asking in Arabic / Russian / Turkish, do we:

(a) Quote the source-language excerpt verbatim and translate the assistant's surrounding text, or
(b) Translate the policy excerpt into the traveler's language with a "translated by assistant" disclaimer, or
(c) Always answer in the source language with a "the source policy is in English" note?

**Current draft.** Implicit (b) — answer in traveler's language, citation by `doc_id`. No verbatim quoting required.

**Why it's open.** Legal exposure on (b). (a) reads worse for the traveler. (c) is friction.

**Owner.** Product + Legal.

## 8. PII collection scope on `TripIntent`

**Question.** The extract node refuses to put name, email, phone, document numbers, payment data on `TripIntent` and routes them to `CustomerProfile` / refusal. Is this correct? Specifically:

- **Name for travel documents** — needed for a final booking, but not for trip planning. Currently goes to `CustomerProfile` only after the `store_profile` consent. Is that the right trigger?
- **Contact channel** — needed for `create_quote_request`. Currently asked at handoff / quote time. Confirm.
- **Date of birth** — needed for child age band confirmation in some cases. Currently refused. Is "age" (integer) acceptable as a softer signal?

**Owner.** Product + Legal + TA-016 (memory architecture).

**Impact.** `nodes/extract_trip_intent.v1.md` "PII rule" needs to converge with TA-016.

## 9. Token-budget thresholds — concrete numbers

**Question.** `cost-controls.md` lists `WARNED` / `FALLBACK` / `CUTOFF` thresholds as "TBD with product". The prompts here behave correctly at each state but the trigger thresholds aren't set.

**Owner.** Product + Finance.

**Impact.** Eval scenarios under each state cannot be exercised until thresholds exist.

## 10. Tool schema ids — provisional schemas

**Question.** Several tool templates reference `args_schema_ref` ids that don't yet exist in `docs/contracts/`:

- `catalog_destination_query.v1` (`get_destination_details`)
- `catalog_price_freshness_query.v1` (`check_price_freshness`)
- `catalog_quote_request.v1` (`create_quote_request`)
- `handoff.v1` (`handoff_to_human_agent`)
- `rag_query.v1` (`retrieve_policy_context`)

**Why it's open.** TA-002 deferred the RAG family explicitly; the rest are downstream-owned by Travel Catalog (TA-007 / catalog work item).

**Owner.** TA-002 follow-up + Travel Catalog.

**Impact.** The body shapes in `tools/*.template.v1.md` are this-prompt's expectation; if Catalog publishes different shapes, the templates need a version bump.

## 11. Deprecation window length for prompts

**Question.** When a `prompt.v(N+1)` ships, how long does `prompt.vN` stay loadable for in-flight conversations?

**Current draft.** README says "open question". Same shape as the TA-002 contracts deprecation window.

**Owner.** Engineering.

**Impact.** Prompt registry behavior in TA-003.

---

These questions are tracked here so reviewers of this proposal can see exactly what's not yet decided. None of them block writing TA-003 against the prompts as drafted — TA-003 reads ids and shapes; the answers above sharpen content and thresholds within the same shapes.
