"""Provider integrations for Travel Catalog (request-path adapters).

This package is the home of every provider-specific client that satisfies a
provider-neutral protocol exported by an app under ``travel_catalog.apps``.
Today it contains a single sub-package — ``irix`` — implementing
``travel_catalog.apps.mcp_tools.hotels_search_client.HotelsSearchClient``.

Adding a second provider (sabre, hotelbeds, …) should mean:

* Drop in a sibling sub-package implementing the protocol.
* Point ``CATALOG_HOTELS_SEARCH_CLIENT`` at the new dotted path.
* Optionally adjust :func:`get_hotels_search_client` if richer DI is needed.

No app code under ``apps/`` should import from this package directly —
they all go through the factory below so the seam stays inverted.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.conf import settings
from django.utils.module_loading import import_string

if TYPE_CHECKING:  # pragma: no cover - typing only
    from travel_catalog.apps.mcp_tools.hotels_search_client import (
        HotelsSearchClient,
    )

# Module-level cache. Settings are static within a Django process; the
# client carries its own httpx session and OAuth token cache, so making it
# a singleton avoids paying the connection-pool setup per request.
_INSTANCE: object | None = None


def get_hotels_search_client() -> HotelsSearchClient:
    """Return the configured ``HotelsSearchClient`` implementation.

    Reads the dotted-path import target from
    ``settings.CATALOG_HOTELS_SEARCH_CLIENT`` and caches the instance for
    the lifetime of the process. Tests that swap providers must call
    :func:`reset_hotels_search_client` first (or use
    ``override_settings``-aware fixtures).
    """

    global _INSTANCE
    if _INSTANCE is None:
        klass = import_string(settings.CATALOG_HOTELS_SEARCH_CLIENT)
        _INSTANCE = klass()
    return _INSTANCE  # type: ignore[return-value]


def reset_hotels_search_client() -> None:
    """Drop the cached client. Test-only — production code never calls this."""

    global _INSTANCE
    if _INSTANCE is not None and hasattr(_INSTANCE, "close"):
        try:
            _INSTANCE.close()
        except Exception:  # noqa: BLE001, S110 - best-effort cleanup, test-only path
            # The production lifecycle never tears down the client
            # mid-process. Swallow so a bad cached client can always be
            # replaced; the integration's own logger emits structured
            # events on every HTTP failure anyway.
            pass
    _INSTANCE = None
