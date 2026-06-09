# Why these Catalog examples are rejected

Schema: `json-schema/catalog.json` (`$defs/CatalogSearchRequest`, `$defs/CatalogSearchResponse`, `$defs/CatalogOffer`).
Rule reference: README rule #4 (raw provider data does not leak), rule #5 (cache vs. live is explicit), naming convention (schema_version literal).

| File | Schema target | Violated rule |
| --- | --- | --- |
| `offer_missing_provider_meta.json` | `CatalogOffer` | `provider_meta` is `required`. Without provider attribution, consumers cannot trace an offer back to its source (audit, deduplication, billing). |
| `offer_provider_meta_incomplete.json` | `CatalogOffer` | `ProviderMeta.required` is `["provider", "provider_offer_id"]`. The example is missing `provider_offer_id`. **Bonus:** the inline `raw_provider_response` blob on `ProviderMeta` demonstrates a *raw provider leak* — design rule #4 says raw payloads must be referenced via `raw_payload_ref` (a pointer to object storage), never inlined. Schema-level: `ProviderMeta` does not list `raw_provider_response` as a property; while `additionalProperties` is not closed (consumers must tolerate extras), writers MUST use `raw_payload_ref` for raw payloads. |
| `search_request_wrong_schema_version.json` | `CatalogSearchRequest` | `schema_version` is `const: "catalog_search.v1"`. `"catalog.v1"` is the file-level family namespace, not the request schema literal. Writers must emit the exact literal so consumers can route. |
| `search_response_missing_served_from.json` | `CatalogSearchResponse` | `served_from` is `required` and enum `live | cache | mixed`. Per rule #5, freshness provenance is mandatory on every response so the UI can refuse to present stale prices as guaranteed. |
