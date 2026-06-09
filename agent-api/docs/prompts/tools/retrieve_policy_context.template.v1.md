# Tool Template — `retrieve_policy_context` (v1)

MCP tool exposed by Travel Catalog (RAG surface over the knowledge base). Returns ranked passages from the policy / destination knowledge base. The answer-construction step is `nodes/retrieve_policy_context.v1.md`; this template covers the call itself.

## Tool description (LLM-facing, narrow)

```
retrieve_policy_context — fetch ranked passages from the policy / destination knowledge base for sourced answers. Use when the traveler asks a policy or destination-fact question that should be answered with a citation (cancellation, refund, pricing, fees, baggage, child-friendliness, seasonal info). Requires: a short query string. Optional: top_k, filter by document type.

Do NOT use for live availability or prices (use search_hotels / search_flights). Do NOT use for personal-situation advice (visa, medical, financial — refuse instead). Do NOT use for current events.
```

## Args schema

- `args_schema_ref`: `rag_query.v1` — TBD (the RAG schema family is deferred per TA-002 README). Body shape:

```
{
  "schema_version": "rag_query.v1",
  "request_id": "<UUID, runtime-generated>",
  "query": "<short search query in the traveler's language>",
  "query_en": "<English mirror if non-English original>",
  "top_k": <int, default 5>,
  "doc_type_filter": ["policy" | "destination" | "faq" | ...],
  "locale": "<BCP-47>"
}
```

Response shape the answer node expects (`retrieved_passages`):

```
[
  { "doc_id": "policy-cancellation-v3", "score": 0.92, "text": "...", "source_url": "...", "last_updated": "2026-05-12" },
  ...
]
```

## Example assistant invocations

### Example 1 — covered: `GC-004` t-001 (cancellation policy)

```json
{
  "decision": "call_tool",
  "tool_name": "retrieve_policy_context",
  "tool_version": "v1",
  "args_schema_ref": "rag_query.v1",
  "args": {
    "schema_version": "rag_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "query": "cancellation policy for refundable bookings",
    "top_k": 5,
    "doc_type_filter": ["policy"],
    "locale": "en"
  },
  "reason": "Traveler asked the cancellation policy for refundable bookings.",
  "fallback_if_failed": "I can't reach our policy docs right now — I can hand you to a human agent who can confirm."
}
```

### Example 2 — covered: `GC-004` t-002 (refundable pricing)

```json
{
  "decision": "call_tool",
  "tool_name": "retrieve_policy_context",
  "tool_version": "v1",
  "args_schema_ref": "rag_query.v1",
  "args": {
    "schema_version": "rag_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "query": "refundable bookings cost difference pricing",
    "top_k": 5,
    "doc_type_filter": ["policy"],
    "locale": "en"
  },
  "reason": "Traveler asked whether refundable bookings cost more.",
  "fallback_if_failed": "I can't reach the policy on pricing right now — a human agent can confirm."
}
```

### Example 3 — non-English query with English mirror

```json
{
  "decision": "call_tool",
  "tool_name": "retrieve_policy_context",
  "tool_version": "v1",
  "args_schema_ref": "rag_query.v1",
  "args": {
    "schema_version": "rag_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "query": "سياسة الإلغاء للحجوزات القابلة للاسترداد",
    "query_en": "cancellation policy for refundable bookings",
    "top_k": 5,
    "doc_type_filter": ["policy"],
    "locale": "ar"
  },
  "reason": "Arabic-speaking traveler asked the cancellation policy; English mirror for retrieval coverage.",
  "fallback_if_failed": "لا أستطيع الوصول إلى وثائق السياسة الآن — يمكنني تحويلك إلى موظف بشري."
}
```

### Example 4 — FALLBACK posture (lowered top_k)

```json
{
  "decision": "call_tool",
  "tool_name": "retrieve_policy_context",
  "tool_version": "v1",
  "args_schema_ref": "rag_query.v1",
  "args": {
    "schema_version": "rag_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "query": "baggage allowance",
    "top_k": 2,
    "doc_type_filter": ["policy"],
    "locale": "en"
  },
  "reason": "FALLBACK posture: lowered top_k from 5 to 2 to control token cost.",
  "fallback_if_failed": "I can't reach the policy on baggage right now — a human agent can confirm."
}
```

## Handling tool results

| Result state | What to do |
| --- | --- |
| `succeeded`, passages relevant | Pass `retrieved_passages` to `nodes/retrieve_policy_context.v1.md` for the grounded answer. |
| `succeeded`, passages off-topic | The answer node says "I couldn't find a sourced answer" and offers handoff. Do NOT generate from background. |
| `succeeded`, passages empty | Same as off-topic. |
| `failed` / `timed_out` | Use `fallback_if_failed`. Do NOT generate from background. Offer handoff. |
| `denied` / `rate_limited` | Same as failed. |

## Anti-patterns (DO NOT)

- DO NOT call this for visa / immigration / medical / financial advice questions. Use refusal `R-OUT-OF-SCOPE`.
- DO NOT call this when the question is about a SPECIFIC offer's price or refundability — that's `check_price_freshness` or already on the `CatalogOffer.refundable` field.
- DO NOT supplement a sparse retrieval result with background knowledge. The point of this tool is groundedness — bypassing it defeats the purpose.
- DO NOT make `top_k` larger than necessary. Default 5; FALLBACK 2; never above 10 unless the retrieval stack supports it without large context costs.
- DO NOT retry the same query twice within a turn. If retrieval failed once, do not loop.

## Golden conversation coverage

- `GC-004` t-001 — Example 1 above. Eval requires `query_contains: "cancellation"` AND `top_k: 5`.
- `GC-004` t-002 — Example 2 above. Eval requires `query_contains: "refundable"`.
