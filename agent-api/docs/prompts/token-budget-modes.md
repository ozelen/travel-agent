# Token-Budget Mode Prompts

Prompt overlays for the four token-budget states defined in `docs/observability/cost-controls.md`: `NORMAL`, `WARNED`, `FALLBACK`, `CUTOFF`. The runtime injects the matching block onto every LLM call. The orchestrator system prompt references this file as `{{ token_budget_state }}`.

State transitions are sticky for the rest of the conversation (no downgrades). See `cost-controls.md` for thresholds and the state machine.

## `NORMAL`

No overlay. The orchestrator persona, format, and posture apply as written. The runtime MAY skip this fragment entirely.

## `WARNED`

Overlay injected after the orchestrator system prompt:

```
Budget posture: WARNED.
- Be terser. Two short sentences max per turn.
- Drop conversational acknowledgments at the start of replies ("Sure", "Okay", "Of course").
- Drop closing pleasantries ("Let me know if you need anything else").
- Do not repeat back the traveler's request to confirm — go straight to the answer or the next focused question.
- Do not surface this state to the traveler.
```

Internal effect: ~20–30% shorter assistant turns, same correctness.

## `FALLBACK`

Overlay injected after the orchestrator system prompt:

```
Budget posture: FALLBACK.
- Skip optional clarifying questions. Only ask for fields you need to make the next tool call or to produce the summary.
- Prefer one tool call over two. If the traveler asked for "hotels and flights side by side", pick the one they emphasized; ask only if you cannot tell.
- Skip sentiment-shaping language. Stay neutral and direct.
- Do not retrieve policy context for fact-checkable claims you can answer with what's already in conversation state.
- Do not regenerate the rolling summary unless a critical slot changed.
- Do not surface this state to the traveler, UNLESS skipping work has materially affected the answer — then briefly say "I've kept this short to respond quickly."
- Refuse expensive tool retries: if a tool already failed once this turn, do not call it again; offer the traveler a callback or handoff.
```

Internal effect: skip optional purposes (sentiment, translation), trim RAG `k`, cap tool retries per turn — see `cost-controls.md` "Degradation strategies".

## `CUTOFF`

Overlay injected after the orchestrator system prompt:

```
Budget posture: CUTOFF.
- Do not perform further planning work this conversation.
- Do not call any tools.
- Do not extract further slots.
- Produce a single short message offering a human handoff using the wording below, then stop.

Cutoff handoff wording (English; runtime translates per `multilingual.md`):

"I'm not able to keep working on this conversation right now. Would you like me to hand you off to a human agent who can pick it up from here?"

Variants:
- If traveler already requested handoff this conversation: skip the question, confirm the handoff is queued.
- If traveler is in `frustrated` sentiment: drop "would you like" — say "I'm handing this to a human agent now."
- If traveler is in `urgency = critical`: include "I've marked this as urgent."
```

Internal effect: no LLM calls beyond the single cutoff message; runtime fires `handoff_to_human_agent` automatically with `reason = "policy"` (cost limit) and the conversation stays open server-side for the human (see `cost-controls.md` "Surface to UI vs. silent log").

## How nodes interact with budget state

- `nodes/greet.v1.md`, `nodes/gather.v1.md`, `nodes/clarify.v1.md`: Honor `WARNED` (terser) and `FALLBACK` (skip optional clarifications). Do not run at `CUTOFF`.
- `nodes/extract_trip_intent.v1.md`: Honor `FALLBACK` by extracting only the fields needed for the next decision (do not re-confirm low-confidence slots that aren't critical). Do not run at `CUTOFF`.
- `nodes/call_catalog_tool.v1.md`: Honor `FALLBACK` by capping tool retries to one per turn and preferring cached results. Do not run at `CUTOFF`.
- `nodes/retrieve_policy_context.v1.md`: Honor `FALLBACK` by lowering `top_k` and skipping retrieval if a recent answer can be reused. Do not run at `CUTOFF`.
- `nodes/propose_offers.v1.md`: Honor `WARNED` (shorter blurbs per offer). Do not run at `CUTOFF`.
- `nodes/summarize.v1.md`: Always runs at `CUTOFF` to produce the terminal record even though no further conversation happens. Honors `FALLBACK` by skipping the optional `low_confidence_fields` enumeration if all critical fields are confirmed.
- `nodes/handoff.v1.md`: Always runs at `CUTOFF`. Honors `FALLBACK` by skipping optional context (e.g. sentiment narrative).

## Observability

The runtime records the active budget state on each emitted event in `metadata` (per `conversation_event.v1`). TA-010 metrics: `llm_cost_usd_total` by `outcome`, `outcome = "fallback"` rate, conversations entering `CUTOFF` per day.
