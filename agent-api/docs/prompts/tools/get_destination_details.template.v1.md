# Tool Template — `get_destination_details` (v1)

MCP tool exposed by Travel Catalog. Returns curated, authorized destination facts (weather norms, peak seasons, currency, language, safety notes maintained by the catalog editorial team). NOT a freeform web lookup. NOT a substitute for `retrieve_policy_context` on policy questions.

Used by `nodes/call_catalog_tool.v1.md` for destination-fact questions; result returned to the assistant turn directly.

## Tool description (LLM-facing, narrow)

```
get_destination_details — fetch curated facts about a destination from the authorized catalog (best months to visit, weather norms, language, currency, average price band, child-friendliness notes, etc.). Use when the traveler asks a factual destination question that the catalog editorial team owns. Requires: a destination identifier (IATA, city, or catalog_ref).

Do NOT use for cancellation / refund / booking policy (use retrieve_policy_context). Do NOT use for visa / immigration rules (refuse — out of scope). Do NOT use to confirm a hotel name or to fetch an offer (use search_hotels).
```

## Args schema

- `args_schema_ref`: `catalog_destination_query.v1` — TBD by Catalog; not in the current TA-002 contract bundle. The args shape proposed below is the minimum the prompt assumes.
- Body shape:

```
{
  "schema_version": "catalog_destination_query.v1",
  "request_id": "<UUID, runtime-generated>",
  "destination": { "iata": "...", "city": "...", "country_code": "...", "catalog_ref": "..." },
  "topics": ["weather" | "seasons" | "currency" | "language" | "child_friendliness" | "general"],
  "locale": "<BCP-47>"
}
```

NOTE: `args_schema_ref` for this tool is provisional. Until Catalog publishes the canonical schema id, the runtime resolves it to whatever is registered in `tools/<env>.yaml`. See `open-questions.md`.

## Example assistant invocations

### Example 1 — "is October good in Istanbul"

```json
{
  "decision": "call_tool",
  "tool_name": "get_destination_details",
  "tool_version": "v1",
  "args_schema_ref": "catalog_destination_query.v1",
  "args": {
    "schema_version": "catalog_destination_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "destination": { "iata": "IST", "city": "Istanbul", "country_code": "TR" },
    "topics": ["weather", "seasons"],
    "locale": "en"
  },
  "reason": "Traveler asked whether October is a good time for Istanbul.",
  "fallback_if_failed": "I don't have curated facts for Istanbul handy right now — want me to keep going with planning anyway?"
}
```

### Example 2 — "kid-friendly Phuket"

```json
{
  "decision": "call_tool",
  "tool_name": "get_destination_details",
  "tool_version": "v1",
  "args_schema_ref": "catalog_destination_query.v1",
  "args": {
    "schema_version": "catalog_destination_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "destination": { "iata": "HKT", "city": "Phuket", "country_code": "TH" },
    "topics": ["child_friendliness", "general"],
    "locale": "en"
  },
  "reason": "Family with two kids; traveler asked if Phuket is a good choice for kids.",
  "fallback_if_failed": "I don't have detailed family notes for Phuket — happy to continue with the planning and let a human agent fill the gap."
}
```

### Example 3 — multilingual ("hangi para birimi", Turkish)

```json
{
  "decision": "call_tool",
  "tool_name": "get_destination_details",
  "tool_version": "v1",
  "args_schema_ref": "catalog_destination_query.v1",
  "args": {
    "schema_version": "catalog_destination_query.v1",
    "request_id": "{{ runtime_request_id }}",
    "destination": { "iata": "BCN", "city": "Barcelona", "country_code": "ES" },
    "topics": ["currency", "language"],
    "locale": "tr"
  },
  "reason": "Turkish-speaking traveler asked currency / language for Barcelona.",
  "fallback_if_failed": "Şu anda Barselona için katalog bilgilerine ulaşamıyorum."
}
```

## Handling tool results

| Result state | What to do |
| --- | --- |
| `status = "succeeded"` | Use the returned facts to answer in plain prose. Cite that this comes from the catalog editorial set if the traveler asks for a source. Do not over-quote. |
| `status = "succeeded"`, fields empty for the asked topic | Honest "I don't have that on file for <destination>" + offer either RAG lookup or handoff. |
| `status = "failed"` / `timed_out` | Use `fallback_if_failed`. Do NOT generate destination facts from background knowledge under failure — the tool is the authority. |
| `status = "denied"` / `rate_limited` | Same as `failed`. |

## Anti-patterns (DO NOT)

- DO NOT call this for visa / immigration questions. Use refusal `R-OUT-OF-SCOPE` instead.
- DO NOT call this to confirm whether a hotel exists — use `search_hotels`.
- DO NOT supplement a sparse tool result with background knowledge. If the catalog didn't return it, say so.
- DO NOT call this for current-events / news questions ("is it safe right now"). That's outside scope for the catalog.

## Golden conversation coverage

Not directly used by any of the 6 golden conversations as a primary tool call — but it can appear as a follow-up turn in `GC-001` ("is August a good time for Phuket?") or `GC-003` ("is October the off-season in Istanbul?"). The eval pack should add at least one destination-details scenario in a future TA-013 wave.
