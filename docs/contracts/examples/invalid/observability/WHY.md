# Why these Observability examples are rejected

Schema: `json-schema/observability.json` (`$defs/TurnObservability`, `$defs/TokenUsage`).
Rule reference: README rule #7 — token accounting is per-event AND per-turn; observability writers must always identify the model.

| File | Violated rule |
| --- | --- |
| `missing_model_id.json` | `TokenUsage.required` is `["schema_version", "provider", "model_id"]`. Without `model_id`, cost attribution and per-model rate-limit accounting are impossible. |
| `missing_token_usage_total.json` | `TurnObservability.required` includes `token_usage_total`. Per rule #7, every turn must publish a token aggregate even if individual events also carry it — observability consumers query the turn-level aggregate, not the event stream. |
| `negative_tokens.json` | `TokenUsage.input_tokens` has `minimum: 0`. Negative token counts indicate a counter bug at the writer and must be rejected at ingestion. |
| `wrong_schema_version.json` | `TurnObservability.schema_version` is `const: "turn_observability.v1"`. The string `"observability.v1"` is the file-family namespace and not a valid schema literal. |
