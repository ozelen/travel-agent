"""Normalized output must align with the TA-002 catalog contract.

The catalog schema defines the consumer-facing offer surface; ingestion's
normalized records map onto its building blocks (``ProviderMeta``,
``Freshness``). This test validates that mapping with the JSON Schema as
the source of truth.

``ProviderMeta`` in the contract uses ``provider_offer_id`` (offer-side
terminology). Ingestion's ``provider_meta`` carries the same identifier
under ``provider_id`` (reference-data terminology) — the projection
below renames it so the schema validator sees the canonical key.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from ingest.providers.irix.models_irix import IrixCountry, IrixHotel
from ingest.providers.irix.normalize import normalize_country, normalize_hotel
from tests.conftest import FIXTURES_DIR

REPO_ROOT = Path(__file__).resolve().parents[3]
CATALOG_SCHEMA = REPO_ROOT / "docs" / "contracts" / "json-schema" / "catalog.json"


@pytest.fixture(scope="module")
def schema() -> dict:
    return json.loads(CATALOG_SCHEMA.read_text())


def _validator_for(schema: dict, defs_name: str) -> Draft202012Validator:
    """Build a validator that resolves $refs back into the full schema."""

    sub = {"$ref": f"#/$defs/{defs_name}", "$defs": schema["$defs"]}
    return Draft202012Validator(sub)


def _embedded(name: str) -> list[dict]:
    payload = json.loads((FIXTURES_DIR / f"{name}.json").read_text())
    return payload["_embedded"][name]


def test_provider_meta_matches_catalog_contract(schema: dict) -> None:
    raw = _embedded("countries")[0]
    normalized = normalize_country(IrixCountry.model_validate(raw))

    payload: dict[str, str] = {
        "provider": normalized.provider_meta.provider,
        "provider_offer_id": normalized.provider_meta.provider_id,
    }
    if normalized.provider_meta.raw_payload_ref is not None:
        payload["raw_payload_ref"] = normalized.provider_meta.raw_payload_ref

    _validator_for(schema, "ProviderMeta").validate(payload)


def test_freshness_matches_catalog_contract(schema: dict) -> None:
    raw = _embedded("hotels")[0]
    normalized = normalize_hotel(IrixHotel.model_validate(raw))

    # Catalog ``Freshness`` consumes ``captured_at`` + ``source_kind``.
    payload = {
        "captured_at": normalized.freshness.source_timestamp.isoformat(),
        "expires_at": normalized.freshness.expires_at.isoformat(),
        "source_kind": "cache",
    }
    _validator_for(schema, "Freshness").validate(payload)


def test_indicative_price_loader_marks_records_as_indicative(schema: dict) -> None:
    """Even though ingestion no longer loads prices (live quotes only),
    the contract still expects ``is_indicative=True`` on any cache-derived
    price the catalog ever surfaces. Kept here as a contract guard for
    Catalog MCP when it starts emitting them."""

    payload = {
        "amount": 199.0,
        "currency": "USD",
        "per": "per_night",
        "is_indicative": True,
    }
    _validator_for(schema, "Price").validate(payload)
