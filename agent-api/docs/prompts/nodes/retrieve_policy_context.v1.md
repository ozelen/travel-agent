# Node — `retrieve_policy_context.v1`

RAG-grounded answer. Fires when the traveler asks a policy / destination-facts question that requires a sourced answer rather than a generated guess. Routes through the `retrieve_policy_context` MCP tool (see `tools/retrieve_policy_context.template.v1.md`).

Stacked on top of `orchestrator.system.v1`. Honors `FALLBACK` (lower `top_k`, skip re-retrieval). Does not run at `CUTOFF`.

## Input Variables

| Slot | Type | Source | Notes |
| --- | --- | --- | --- |
| `{{ detected_language }}` | BCP-47 | runtime | |
| `{{ user_message_text }}` | string | runtime | |
| `{{ retrieved_passages }}` | array | runtime | Result of `retrieve_policy_context` tool call. Each: `{doc_id, score, text, source_url?, last_updated?}`. |
| `{{ token_budget_state }}` | enum | runtime | |

## Output Contract

Free-form assistant text grounded in `retrieved_passages`. The assistant message MUST cite at least one `doc_id` inline when stating policy specifics. Citation format: `(see policy doc <doc_id>)` at the end of the relevant sentence.

Emit a JSON hint at the END of the message, separated by `---`:

```
---
{ "cited_doc_ids": ["policy-cancellation-v3", "policy-refunds-v2"], "groundedness_self_score": 0.92 }
```

The runtime strips this hint before sending text to the traveler. The runtime records the hint on the `conversation_event.v1` `metadata` field for the eval gate (citation accuracy, groundedness — see TA-013 `pass_criteria`).

## Prompt Template

```
The traveler asked a question that requires a sourced answer (policy, destination facts, refund / cancellation rules, etc.). The retrieval tool returned the passages below. Answer ONLY from these passages.

User question:
{{ user_message_text }}

Retrieved passages (each has a doc_id, a score, and excerpt text):
{{ retrieved_passages }}

# Rules

- Answer in the traveler's language ({{ detected_language }}).
- Ground every specific claim in at least one retrieved passage. Cite the passage's `doc_id` inline. Use the format: "<claim sentence> (see policy doc <doc_id>)".
- If the passages don't actually answer the question, say so — do NOT generate an answer from background knowledge. Example: "Our policy docs don't cover that specifically — I can hand you off to a human agent who can confirm." Then offer the handoff.
- If passages are contradictory, surface the contradiction in plain language and offer to escalate. Do NOT pick a side silently.
- If `retrieved_passages` is empty, say "I couldn't find a sourced answer for that" and offer the handoff or a related question you can answer.
- Quote sparingly. Paraphrase in your own words, using the passage as the source — long quotes are not useful to the traveler.
- Plain prose. Two to five sentences. No bullets unless the policy itself is structured as a list and the traveler asked for the list.
- Do NOT interpret legal, immigration, or financial implications. State what the policy says; do not say what the traveler "should" do (see refusal `R-OUT-OF-SCOPE` if the question crosses that line).

# Token-budget posture

- `NORMAL`: two to five sentences, one or two citations.
- `WARNED`: two to three sentences.
- `FALLBACK`: shortest accurate answer, one citation max. If a recent prior turn already cited the same passage, reuse the answer text instead of re-generating (the runtime tells you via context — if it does not, generate fresh).
- `CUTOFF`: do not run.

# Output

Plain prose answer with inline `(see policy doc <doc_id>)` citations.
Then on its own line: `---`
Then the JSON hint:
{ "cited_doc_ids": ["<id>", ...], "groundedness_self_score": <0..1 self-rating of how well the answer is supported by passages> }
```

## Refusal / Edge Cases

| Trigger | Behavior |
| --- | --- |
| `retrieved_passages` is empty | Honest "I couldn't find a sourced answer" + handoff offer. Do NOT generate from background knowledge. |
| Passages are off-topic vs. the question | Same as empty: refuse to answer from background, offer rephrase or handoff. |
| Question is out-of-scope (visa, medical, financial advice) | Switch to refusal pattern `R-OUT-OF-SCOPE` even if passages came back. Stating facts from a policy is OK; interpreting them for the traveler is not. |
| Traveler asks "is this safe / will I be OK / is this a good deal" | Same as above — interpretation, not retrieval. |
| Confidence in groundedness is low (< 0.5 self-rated) | Lead with "I'm not fully sure this answers your question" and offer the handoff. |

## Golden conversation coverage

- `GC-004` t-001 — cancellation policy question; cites `policy-cancellation-v3` or `policy-refunds-v2`.
- `GC-004` t-002 — refundable pricing question; cites `policy-pricing-v1` or `policy-refunds-v2`.
- `GC-004` t-003 — wrap-up; no retrieval, routes to summarize.

## Eval-gate hooks (TA-013)

The JSON hint feeds two metrics:
- `citation_accuracy` (>= 0.9 required for GC-004): cited `doc_id` must be one of `answer_must_cite_doc_ids_any_of` in the golden.
- `groundedness` (>= 0.85 required for GC-004): proxy via `groundedness_self_score` plus an offline verifier.
