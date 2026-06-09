# Why these CustomerProfile examples are rejected

Schema: `json-schema/customer_profile.json`.
Rule reference: README rules #1 (profile separate from intent), #2 (envelope), #8 (consent is first-class).

| File | Violated rule |
| --- | --- |
| `wrong_schema_version.json` | `schema_version` is `const: "customer_profile.v1"`. Writing `customer_profile.v2` against the v1 file is rejected. A v2 must ship in a new file (`customer_profile.v2.json`) per the README "Major (breaking)" rule. |
| `raw_value_no_envelope.json` | `email` is typed as `ExtractedFact`, not raw string. Bare `"anya.petrova@example.com"` violates the envelope (no `value`/`confidence`/`source`/`provenance`). Enforces design rule #2. |
| `missing_required_updated_at.json` | `updated_at` is in `required`. Without it, the durable record cannot be sequenced against later writes. |
| `consent_missing_granted_at.json` | `ConsentRecord.required` includes `granted_at`. A consent record without a timestamp cannot be evidenced; per rule #8, every consent must carry a timestamp + (optional) source turn. |
