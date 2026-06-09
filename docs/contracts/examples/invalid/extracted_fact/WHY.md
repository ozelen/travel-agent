# Why these ExtractedFact examples are rejected

Schema: `json-schema/extracted_fact.json` (`$defs/ExtractedFact`).
Rule reference: README "Design rules baked into these schemas" #2 — every extracted fact carries an envelope.

| File | Violated rule |
| --- | --- |
| `missing_confidence.json` | `ExtractedFact.required` includes `confidence`. The field is absent, so the envelope is incomplete. Every extracted slot value MUST carry confidence so downstream consumers (summary, handoff, UI badge) can route on it. |
| `missing_provenance.json` | `ExtractedFact.required` includes `provenance`. Without `provenance.conversation_id` and `captured_at`, audit joins to the source turn are impossible. |
| `bad_source_enum.json` | `source` is constrained to `FactSource` enum (`utterance | inferred | catalog | provider | agent | system_default`). `"guessed"` is outside the enum. Note: per README, consumers must treat *unknown enum values* defensively, but writers (Agent API extractor) MUST emit a known value. |
