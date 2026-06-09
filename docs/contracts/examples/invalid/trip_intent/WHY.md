# Why these TripIntent examples are rejected

Schema: `json-schema/trip_intent.json`.
Rule reference: README rule #1 (per-conversation), #2 (envelope), validation rule "enums extensible — writers must use known values".

| File | Violated rule |
| --- | --- |
| `missing_status.json` | `status` is `required`. A trip intent without lifecycle state cannot be routed by the orchestrator (draft / ready_for_summary / summarized / handed_off / abandoned). |
| `bad_status_enum.json` | `status` must be one of `TripIntentStatus` enum values. `"in_progress"` is not in the enum. Writers must emit a defined value; consumers tolerate unknowns. |
| `budget_missing_currency.json` | The wrapping `ExtractedFact` is missing `provenance` (required). **Important schema gap:** the trip-intent schema declares slot fields like `budget` as a bare `ExtractedFact` whose `value` is `{"description": "Generic. ..."}` — meaning the schema does NOT validate that `value` conforms to the inner `Budget` shape (currency required, etc.). Inner-shape validation is enforced on the Pydantic side (`ExtractedFact[Budget]`) but is invisible to JSON-Schema-only consumers. This is an open follow-up: either parameterise the JSON Schema (compose `value: {$ref: Budget}` per slot), or document that consumers reading off the wire must apply a second pass. |
| `confidence_out_of_range.json` | `ExtractedFact.confidence` has `minimum: 0, maximum: 1`. A value of `1.4` is out of range — confidence is a probability, not a score. |
