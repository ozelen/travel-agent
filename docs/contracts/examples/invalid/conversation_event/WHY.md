# Why these ConversationEvent examples are rejected

Schema: `json-schema/conversation_event.json`.
Rule reference: README rule #3 (multilingual = original + normalized), rule #7 (token accounting per event).

| File | Violated rule |
| --- | --- |
| `missing_turn_id.json` | `turn_id` is `required` on every event. Events must be groupable into turns so summary, observability, and SSE replay can reconstruct turn boundaries. |
| `message_without_text.json` | `MessageContent.required` is `["text"]`. A `user_message` event with a `message` object that has only `language` (no `text`) is incomplete. **Bonus rule (documented, not yet schema-enforced):** per README rule #3, user text MUST carry the language envelope — currently consumers must enforce this in writer code; schema enforcement is an open follow-up. |
| `bad_event_type.json` | `type` is constrained to the `EventType` enum. `"user_typing"` is outside the enum (typing indicators are out of scope for this contract). |
| `fact_payload_missing_confidence.json` | `ExtractedFactPayload.required` includes `confidence`. A `fact_extracted` event must carry confidence so subscribers (Human Agent UI, summary regenerator) can route on it without reading the source ExtractedFact. |
