"""ISO 3166-1 alpha-2 → IRIX nationality numeric id.

The IRIX search endpoints take ``occupancy.leaderNationality`` as a
numeric id (the row id from ``/mapping/v1/nationalities``). Callers of
the MCP layer speak ISO codes; this resolver bridges the two using the
reference data already loaded by the ingestion side
(``travel_catalog.apps.reference_data.Nationality``).

Resolution rules:

* ``iso`` is case-insensitive; ``"gb"`` and ``"GB"`` resolve to the same
  row.
* Only ``provider="irix"`` rows are considered (the table is multi-
  provider by design).
* Misses raise :class:`NationalityResolutionError` — the integration
  layer surfaces these as 400-ish errors, never as silent fallbacks
  (silently coercing to a default nationality would be a correctness
  bug — pricing varies by nationality).
"""

from __future__ import annotations

from travel_catalog.apps.reference_data.models import Nationality


class NationalityResolutionError(LookupError):
    """No IRIX nationality row matches the given ISO code."""

    def __init__(self, iso: str):
        super().__init__(f"No IRIX nationality found for ISO code {iso!r}")
        self.iso = iso


def resolve_iso_to_irix_nationality(iso: str) -> int:
    """Return the IRIX numeric nationality id for the given ISO alpha-2 code.

    Raises :class:`NationalityResolutionError` when no row matches or
    when the row's ``provider_id`` cannot be coerced to an int (data
    integrity issue — the ingestion side should never write a non-numeric
    ``provider_id`` for IRIX nationalities).
    """

    if not iso:
        raise NationalityResolutionError(iso)

    try:
        row = Nationality.objects.get(provider="irix", iso__iexact=iso)
    except Nationality.DoesNotExist as exc:
        raise NationalityResolutionError(iso) from exc

    if not row.provider_id:
        raise NationalityResolutionError(iso)
    try:
        return int(row.provider_id)
    except (TypeError, ValueError) as exc:
        raise NationalityResolutionError(iso) from exc
