# Why these Summary examples are rejected

Schema: `json-schema/summary.json` (`$defs/RollingSummary`, `$defs/ConversationSummary`).

| File | Schema target | Violated rule |
| --- | --- | --- |
| `rolling_source_range_missing_from_sequence.json` | `RollingSummary` | `TurnRange.required` is `["from_turn_id", "to_turn_id", "from_sequence", "to_sequence"]`. Missing `from_sequence` makes the range non-orderable across versions. **Referential bonus (not schema-enforced):** writers must also ensure `from_turn_id`/`to_turn_id` reference real turns in the conversation — that integrity check belongs to the persistence layer / writer code (open follow-up to schema this with a `format: "turn_id"` and a join check). |
| `rolling_version_zero.json` | `RollingSummary` | `version` has `minimum: 1`. Versioning starts at 1 so consumers can use 0 as a sentinel for "never summarized." |
| `terminal_missing_recap_text.json` | `ConversationSummary` | `recap_text` is `required`. The terminal summary's whole purpose is to hand off prose context to a human agent — without recap text it has no payload. |
| `terminal_bad_handoff_reason.json` | `ConversationSummary` | `handoff_reason` is constrained to `HandoffReason` enum. `"user_changed_mind"` is outside the enum (valid: `ready_for_human | user_requested | low_confidence | frustration | policy | provider_failure | other`). Use `other` if no enum matches. |
