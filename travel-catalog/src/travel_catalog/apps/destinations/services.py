"""Destination services — the only entry-point for MCP tools and admin.

Tools and admin call `lookup_destination`, `get_destination_details`, etc.
Direct ORM access from `mcp_tools/` is a code smell.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import Airport, Destination


@dataclass(frozen=True, slots=True)
class DestinationDetails:
    """LLM-safe destination payload (no internal-only fields)."""

    catalog_ref: str
    name: str
    country_code: str
    region: str
    city: str
    primary_airport_iata: str
    alternate_names: list[str]


def lookup_destination(catalog_ref: str) -> Destination | None:
    return Destination.objects.filter(
        catalog_ref=catalog_ref, is_active=True
    ).first()


def get_destination_details(catalog_ref: str) -> DestinationDetails | None:
    dest = lookup_destination(catalog_ref)
    if dest is None:
        return None
    return DestinationDetails(
        catalog_ref=dest.catalog_ref,
        name=dest.name,
        country_code=dest.country_code,
        region=dest.region,
        city=dest.city,
        primary_airport_iata=dest.primary_airport_iata,
        alternate_names=list(dest.alternate_names or []),
    )


def find_airport(iata: str) -> Airport | None:
    return Airport.objects.filter(iata=iata.upper(), is_active=True).first()
