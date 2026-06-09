"""Redis cache for the catalog hotel-search MCP tools.

Three namespaces live here, matching the design doc
(``docs/agentic-search/README.md`` §2-3, §6):

* ``hotel:<provider_id>:offer:<fingerprint>`` — one normalized
  ``CatalogOffer`` (JSON) per (hotel, fingerprint). 15-minute default
  TTL; bookable but explicitly tagged as ``source_kind="cache"`` so the
  UI marks them indicative.
* ``search:fingerprint:<sha1>`` — fingerprint → list of hotel ids that
  fed it. Lets ``shortlist_with_prices`` short-circuit when the same
  trip is re-run with a different hotel ordering.
* ``search:run:<catalog_run_id>:state`` — hot copy of the search run
  state (the durable record lives in ``CatalogSearchRun``). Used to
  serve ``refine_search`` without a DB round-trip on the common path.

All payloads are stored as JSON strings; Redis is opaque to pydantic so
we materialize them through the same models the MCP boundary uses, which
gives us defensive validation on the way back out.

The module exposes a thin Pythonic API. Tests can swap the underlying
Redis client by overriding ``DJANGO_CACHE_ALIAS`` and pointing
``CACHES["default"]`` at a fake.
"""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from typing import Any

from django.conf import settings

from .schemas import CatalogOfferModel, SearchRunState

# --- defaults -------------------------------------------------------------

DEFAULT_OFFER_TTL_SECONDS = int(
    getattr(settings, "CATALOG_OFFER_CACHE_TTL_SECONDS", 15 * 60)
)
DEFAULT_RUN_TTL_SECONDS = int(
    getattr(settings, "CATALOG_SEARCH_RUN_CACHE_TTL_SECONDS", 30 * 60)
)
DEFAULT_FINGERPRINT_TTL_SECONDS = int(
    getattr(settings, "CATALOG_FINGERPRINT_TTL_SECONDS", 15 * 60)
)

_OFFER_KEY = "hotel:{hotel_id}:offer:{fingerprint}"
_FINGERPRINT_KEY = "search:fingerprint:{fingerprint}"
_RUN_KEY = "search:run:{catalog_run_id}:state"


# --- redis access ---------------------------------------------------------


def _redis():
    """Return the django-redis connection or ``None`` if redis is unwired.

    Returning ``None`` keeps the test path soft: SQLite + missing Redis
    still let the tools function, just without caching.

    NOTE: This returns the connection object *without* pinging — the
    actual read/write helpers are wrapped in ``try`` so a refused
    connection or DNS failure on a real call returns the same "miss"
    behaviour without crashing the request.
    """
    try:
        from django_redis import get_redis_connection  # type: ignore[import-untyped]
    except Exception:  # pragma: no cover - exercised only when dep missing
        return None
    try:
        return get_redis_connection("default")
    except Exception:  # pragma: no cover - redis offline in dev/test
        return None


def is_redis_reachable() -> bool:
    """Best-effort liveness check. Used by tests that want to assert
    cache-hit semantics conditionally."""
    client = _redis()
    if client is None:
        return False
    try:
        client.ping()
        return True
    except Exception:
        return False


# --- offer cache ----------------------------------------------------------


def offer_key(fingerprint: str, hotel_provider_id: str) -> str:
    return _OFFER_KEY.format(hotel_id=hotel_provider_id, fingerprint=fingerprint)


def get_offer_by_fingerprint(
    fingerprint: str, hotel_provider_id: str
) -> CatalogOfferModel | None:
    """Return the cached ``CatalogOfferModel`` or ``None`` on miss.

    Returns ``None`` (cache miss) on any Redis failure — connection
    refused, timeout, or bad payload. The tool path still works without
    Redis; it just won't be cached.
    """
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(offer_key(fingerprint, hotel_provider_id))
    except Exception:
        return None
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    try:
        return CatalogOfferModel.model_validate(data)
    except Exception:
        return None


def set_offer(
    fingerprint: str,
    hotel_provider_id: str,
    offer: CatalogOfferModel,
    *,
    ttl_seconds: int | None = None,
) -> None:
    client = _redis()
    if client is None:
        return
    ttl = ttl_seconds if ttl_seconds is not None else DEFAULT_OFFER_TTL_SECONDS
    try:
        client.set(
            offer_key(fingerprint, hotel_provider_id),
            offer.model_dump_json(),
            ex=ttl,
        )
    except Exception:
        # Cache writes are best-effort; the tool succeeds either way.
        return


# --- fingerprint set ------------------------------------------------------


def remember_fingerprint(
    fingerprint: str,
    hotel_provider_ids: list[str],
    *,
    ttl_seconds: int | None = None,
) -> None:
    """Record which hotels participated in a shortlist fingerprint. Useful
    for partial cache hits / cache invalidation reports.
    """
    client = _redis()
    if client is None:
        return
    ttl = ttl_seconds if ttl_seconds is not None else DEFAULT_FINGERPRINT_TTL_SECONDS
    key = _FINGERPRINT_KEY.format(fingerprint=fingerprint)
    payload = json.dumps({"hotel_provider_ids": list(hotel_provider_ids)})
    try:
        client.set(key, payload, ex=ttl)
    except Exception:
        return


def lookup_fingerprint(fingerprint: str) -> list[str] | None:
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(_FINGERPRINT_KEY.format(fingerprint=fingerprint))
    except Exception:
        return None
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        return list(data.get("hotel_provider_ids", []))
    except (TypeError, ValueError):
        return None


# --- search run hot cache -------------------------------------------------


def get_search_run_state(catalog_run_id: str) -> SearchRunState | None:
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(_RUN_KEY.format(catalog_run_id=catalog_run_id))
    except Exception:
        return None
    if raw is None:
        return None
    try:
        data = json.loads(raw)
        return SearchRunState.model_validate(data)
    except Exception:
        return None


def set_search_run_state(
    state: SearchRunState | dict[str, Any] | Any,
    *,
    ttl_seconds: int | None = None,
) -> None:
    """Store the (sanitized) run state.

    Accepts either a pydantic ``SearchRunState`` or a dataclass / dict
    holding the same fields — the cache deliberately rejects anything
    carrying provider secrets by re-validating through ``SearchRunState``.
    """
    client = _redis()
    if client is None:
        return
    if isinstance(state, SearchRunState):
        model = state
    elif is_dataclass(state):
        d = asdict(state)
        # Strip provider-side secrets before they hit Redis.
        d.pop("provider_run_ref", None)
        d.pop("provider_tokens", None)
        d["search_run_id"] = d.pop("catalog_run_id", d.get("search_run_id", ""))
        model = SearchRunState.model_validate(d)
    elif isinstance(state, dict):
        d = dict(state)
        d.pop("provider_run_ref", None)
        d.pop("provider_tokens", None)
        if "catalog_run_id" in d and "search_run_id" not in d:
            d["search_run_id"] = d.pop("catalog_run_id")
        model = SearchRunState.model_validate(d)
    else:
        raise TypeError(f"unsupported state type: {type(state)!r}")
    ttl = ttl_seconds if ttl_seconds is not None else DEFAULT_RUN_TTL_SECONDS
    try:
        client.set(
            _RUN_KEY.format(catalog_run_id=model.search_run_id),
            model.model_dump_json(),
            ex=ttl,
        )
    except Exception:
        return
