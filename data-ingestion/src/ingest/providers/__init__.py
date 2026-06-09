"""Provider adapter contract + registry.

A new provider implements :class:`ProviderAdapter` and registers itself via
:func:`register_provider`. Tasks resolve providers by name through
:func:`get_provider` so the scheduler can pass ``provider_name`` as a Celery
arg (JSON-friendly) and ingestion stays provider-agnostic.

See ``docs/adapter-contract.md`` for the full spec.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from ingest.normalize import (
    NormalizedAirline,
    NormalizedCity,
    NormalizedCountry,
    NormalizedHotel,
    NormalizedLanguage,
    NormalizedLocation,
    NormalizedNationality,
    NormalizedRegion,
)


@runtime_checkable
class ProviderAdapter(Protocol):
    """Contract every provider adapter must implement.

    Each ``fetch_*`` method yields normalized models — provider-shaped
    dicts must NOT cross this boundary. Implementations should be safe to
    call repeatedly (the loader handles idempotency via ``natural_key``).
    """

    name: str

    def authenticate(self) -> None:
        """Acquire / refresh credentials. Idempotent."""

    def fetch_countries(self) -> Iterable[NormalizedCountry]: ...

    def fetch_nationalities(self) -> Iterable[NormalizedNationality]: ...

    def fetch_languages(self) -> Iterable[NormalizedLanguage]: ...

    def fetch_cities(self) -> Iterable[NormalizedCity]: ...

    def fetch_locations(self) -> Iterable[NormalizedLocation]: ...

    def fetch_regions(self) -> Iterable[NormalizedRegion]: ...

    def fetch_airlines(self) -> Iterable[NormalizedAirline]: ...

    def fetch_hotels(self) -> Iterable[NormalizedHotel]: ...


_REGISTRY: dict[str, ProviderAdapter] = {}


def register_provider(adapter: ProviderAdapter) -> None:
    """Register an adapter; later registrations replace earlier ones."""

    _REGISTRY[adapter.name] = adapter


def get_provider(name: str) -> ProviderAdapter:
    """Resolve an adapter by name. Raises :class:`KeyError` if unknown."""

    try:
        return _REGISTRY[name]
    except KeyError as exc:  # pragma: no cover — caller's error.
        raise KeyError(
            f"No ingestion adapter registered for provider '{name}'. Known: {sorted(_REGISTRY)}"
        ) from exc


def known_providers() -> list[str]:
    return sorted(_REGISTRY)
