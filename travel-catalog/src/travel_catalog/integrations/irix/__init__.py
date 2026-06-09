"""IRIX Hotels API integration (TA-006, track B).

Implements
``travel_catalog.apps.mcp_tools.hotels_search_client.HotelsSearchClient``
against the IRIX `/hotels/v1/*` endpoints. The module layout mirrors the
data-ingestion IRIX adapter so the two share patterns even though they
have different concerns (request-path vs. batch loader):

* :mod:`client` — httpx + OAuth + tenacity retry.
* :mod:`endpoints` — typed wrappers, one per IRIX HTTP call.
* :mod:`models_irix` — pydantic v2 shapes for the IRIX request/response.
* :mod:`nationality_resolver` — ISO → IRIX numeric id via reference data.
* :mod:`normalize` — IRIX → ``NormalizedOffer`` mapping.
* :mod:`client_impl` — the public ``IrixHotelsSearchClient`` class.

The only export the rest of the codebase should touch is
``IrixHotelsSearchClient`` (resolved via
``travel_catalog.integrations.get_hotels_search_client``).
"""

from __future__ import annotations

from travel_catalog.integrations.irix.client_impl import IrixHotelsSearchClient

__all__ = ["IrixHotelsSearchClient"]
