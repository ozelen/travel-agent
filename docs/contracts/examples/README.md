# Contract Examples

Status: **DRAFT under TA-002.** Fixtures for the proposal contracts in `../json-schema/` and `../pydantic/`. Consumers should pin against these files until the proposal is adopted, at which point they will move into the shared package alongside the schemas.

## Layout

```
examples/
├── README.md                 ← you are here
├── valid/                    ← one realistic payload per family (12 files)
└── invalid/                  ← rejected payloads grouped by family,
    ├── extracted_fact/         each with a WHY.md explaining the violations
    ├── customer_profile/
    ├── trip_intent/
    ├── conversation_event/
    ├── catalog/
    ├── mcp_tool_call/
    ├── summary/
    └── observability/
```

## valid/ — one realistic payload per family

All valid examples form a single coherent storyline: customer **Anya Petrova** (Dubai, RU/EN speaker) planning a family trip to **Antalya, Turkey** in August 2026. Shared identifiers across files:

- `customer_id`: `cust_01HF3QGYRJ2KMVZN3T8X5W9P0Q`
- `conversation_id`: `conv_01HF3QH7N1A2B3C4D5E6F7G8H9`
- `trip_intent_id`: `ti_01HF3QHD8V2QY3R5N7P0X1Z2K4`
- `request_id`: `req_01HF3QJ0V4D5F6G7H8J9K0L1M2`
- `offer_id`: `off_01HF3QJ4M2N3P5Q6R7S8T9V0W1` (Lara Beach Resort, served from cache, `is_indicative: true`)
- `turn_id`: `turn_012` (the MCP-denied tool call + turn observability aggregate)

| File | Schema | Notable edge case |
| --- | --- | --- |
| `valid/extracted_fact_string.json` | `extracted_fact.json` | RU original_text → EN normalized, high confidence. |
| `valid/extracted_fact_date_range.json` | `extracted_fact.json` | **Low-confidence (0.41)** inferred from AR original_text. |
| `valid/customer_profile.json` | `customer_profile.json` | Three `consents[]` records; loyalty membership; dietary need. |
| `valid/trip_intent.json` | `trip_intent.json` | Multiple `travelers[]` of mixed age bands, AED budget, refundable constraint. |
| `valid/conversation_event.json` | `conversation_event.json` | `type: summary_updated` with `metadata.reason: "CUTOFF"` (token-budget event). |
| `valid/catalog_search_request.json` | `catalog.json#/$defs/CatalogSearchRequest` | Hotel search with `must_be_refundable: true`. |
| `valid/catalog_offer.json` | `catalog.json#/$defs/CatalogOffer` | **Stale price**: `is_indicative: true`, served from cache, with `ProviderMeta.raw_payload_ref`. |
| `valid/catalog_search_response.json` | `catalog.json#/$defs/CatalogSearchResponse` | Mixed `served_from: "mixed"` with a `PRICE_STALE` warning. |
| `valid/mcp_tool_call.json` | `mcp_tool_call.json` | **Authorization denied** — `status: "denied"`, `error.code: "AUTH_INSUFFICIENT_SCOPE"`. |
| `valid/summary_rolling.json` | `summary.json#/$defs/RollingSummary` | Version 3 with multilingual recap (text_language=en, text_original_language=ru). |
| `valid/summary_terminal.json` | `summary.json#/$defs/ConversationSummary` | Has `missing_fields[]` and `low_confidence_fields[]`. |
| `valid/observability_turn.json` | `observability.json#/$defs/TurnObservability` | `failed_tool_calls: 1` aligned with the denied MCP call above. |

## invalid/ — at least 2 rejected examples per family

Each family has its own `WHY.md` mapping each invalid file to the schema rule (or design rule) it violates. Counts:

| Family | Files |
| --- | --- |
| `extracted_fact/` | 3 |
| `customer_profile/` | 4 |
| `trip_intent/` | 4 |
| `conversation_event/` | 4 |
| `catalog/` | 4 |
| `mcp_tool_call/` | 4 |
| `summary/` | 4 |
| `observability/` | 4 |
| **total** | **31** |

The invalid set covers every rule called out by S-002 ("Required Contract Families" + "Deliverable Expectations"):

- missing required fields (every family);
- wrong `schema_version` (customer_profile, catalog, observability);
- missing confidence/provenance on an extracted fact (`extracted_fact/`);
- raw provider payload leaking past `ProviderMeta` (`catalog/offer_provider_meta_incomplete.json`);
- missing language envelope on user text (`conversation_event/message_without_text.json` — schema gap noted in WHY);
- MCP tool call without `audit_id` or `auth` (`mcp_tool_call/`);
- summary referencing a non-existent turn range (`summary/rolling_source_range_missing_from_sequence.json` — schema gap noted in WHY);
- observability event missing model id (`observability/missing_model_id.json`).

## How to regenerate validation locally

These fixtures use JSON Schema Draft 2020-12 with cross-file `$ref` (e.g. `extracted_fact.json#/$defs/ExtractedFact`). The `python-jsonschema` CLI does not resolve cross-file refs out of the box, so use a small harness.

### Quick spot-check (single file)

```bash
# Works for self-contained schemas with no cross-file $ref.
python -m jsonschema \
  -i docs/contracts/examples/valid/extracted_fact_string.json \
  docs/contracts/json-schema/extracted_fact.json
```

### Full sweep with cross-file refs

Run the harness shown below from the repo root (requires `pip install jsonschema referencing`, tested with jsonschema 4.23.0):

```python
# tools/validate_contracts.py
import json, sys
from pathlib import Path
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path("docs/contracts")
schemas, resources = {}, []
for path in sorted((ROOT / "json-schema").glob("*.json")):
    data = json.loads(path.read_text())
    schemas[path.name] = data
    res = Resource(contents=data, specification=DRAFT202012)
    resources += [(data["$id"], res), (path.name, res),
                  (data["$id"].rsplit("/", 1)[0] + "/" + path.name, res)]
registry = Registry().with_resources(resources)

def validator(schema_file, defs=None):
    data = schemas[schema_file]
    schema = data if defs is None else {
        "$schema": data["$schema"], "$id": data["$id"],
        "$ref": f"#/$defs/{defs}", "$defs": data["$defs"]
    }
    return Draft202012Validator(schema, registry=registry)

# Usage:
# validator("trip_intent.json").validate(json.loads(open(...).read()))
# validator("catalog.json", "CatalogOffer").validate(...)
```

The exact harness used to validate every fixture in this directory (12 valid expected-pass + 31 invalid expected-fail = 43 cases) lives in the TA-002 PR description; pin to it from TA-013.

## Backward-compatibility assumptions

These fixtures commit to the lifecycle defined in `../README.md`. Restated here for fixture consumers:

1. **Additive-minor (no new file).** Adding an *optional* field to a contract is a minor change. Fixtures continue to validate; consumers MUST ignore unknown fields. Existing valid fixtures here will keep validating against any future minor.
2. **Breaking = new major file.** A removed field, a renamed field, a changed type, or a stricter `required` set requires a new file (`<family>.v2.json`) and a new `schema_version` literal (`<family>.v2`). The old `.v1` fixtures stay frozen and continue to validate against the `.v1` schema.
3. **Deprecation window.** When a `.vN+1` ships, the `.vN` enters `deprecated` for at least one wave (TBD — see `../open-questions.md`). During that window both `.vN` and `.vN+1` fixtures are maintained side-by-side. After the window, the `.vN` fixtures are deleted in the same PR that deletes the `.vN` schema.
4. **Enum extensibility.** Adding a new enum value is *additive* for writers but *defensive* for readers — readers must treat unknown enum values as `other` / log + skip, never crash. New enum values do not bump the major version.
5. **Schema-version literal is the routing key.** Consumers MUST route on the wire value of `schema_version`, not on a URL or a HTTP header. Every aggregate in `valid/` carries the right literal.

## Open follow-ups surfaced by these fixtures

Filed against the family they touch, not blocking adoption of this proposal:

- **Inner-shape validation.** The `ExtractedFact.value` field is intentionally generic at the JSON Schema layer (`{"description": "Generic. Constrained by consumer schema."}`). Pydantic catches the inner shape (`ExtractedFact[Budget]` etc.); JSON-Schema-only consumers do not. Two options: parameterise the schema per slot, or document a mandatory second-pass on the consumer side. See `invalid/trip_intent/budget_missing_currency.json` WHY for context.
- **User message language envelope.** README design rule #3 mandates the language envelope on user text, but `MessageContent` only marks `text` as required. Schema enforcement is an open follow-up — see `invalid/conversation_event/WHY.md`.
- **Summary → turn referential integrity.** Schema cannot enforce that `RollingSummary.source_range.from_turn_id` references a real conversation turn; writer-side or persistence-layer enforcement only.
- **`ProviderMeta` lockdown.** Currently writers can add extra properties on `ProviderMeta`. Consider `additionalProperties: false` plus `raw_payload_ref` as the ONLY raw-payload escape hatch to fully enforce design rule #4 at the schema layer.
