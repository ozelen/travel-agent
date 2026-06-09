"""MCP tool dispatchers.

Each tool follows the same shape:
  1. parse + validate input (pydantic)
  2. authorize (catalog-side authz backend)
  3. call into a domain service (NO raw SQL here)
  4. strip provider raw payloads from the result
  5. emit an audit event + structured log line
  6. return a typed pydantic output

Timeouts and rate limits are enforced by the dispatcher in `views.py`; this
module focuses on the per-tool body.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils.module_loading import import_string

from travel_catalog.apps.core.services import (
    AuditEvent,
    get_logger,
    utc_now,
    write_audit_event,
)
from travel_catalog.apps.destinations.services import get_destination_details
from travel_catalog.apps.hotels.services import HotelSearchParams, search_hotels
from travel_catalog.apps.pricing.services import check_price_freshness

from . import cache as offer_cache
from .authz import AuthDecision, AuthPrincipal, get_backend
from .hotels_search_client import (
    HotelsSearchClient,
    InMemoryHotelsSearchClient,
    NormalizedOffer,
    OccupancyInput as ClientOccupancy,
    RefinedFilters,
    SearchRequest,
    SearchRunHandle,
    ShortlistRequest,
)
from .schemas import (
    CATALOG_SCHEMA,
    MCP_HOTEL_TOOLS_SCHEMA,
    MCP_TOOL_CALL_SCHEMA,
    CatalogFreshness,
    CatalogHotelLocation,
    CatalogHotelOffer,
    CatalogOfferModel,
    CatalogOfferPublic,
    CatalogPrice,
    CatalogProviderMeta,
    CatalogSearchWarning,
    CheckPriceFreshnessInput,
    CheckPriceFreshnessOutput,
    CreateQuoteRequestInput,
    CreateQuoteRequestOutput,
    DestinationInput,
    FindFlightsLiveInput,
    FindFlightsLiveOutput,
    FindHotelsLocalInput,
    FindHotelsLocalOutput,
    Freshness,
    GetDestinationDetailsInput,
    GetDestinationDetailsOutput,
    HandoffToHumanAgentInput,
    HandoffToHumanAgentOutput,
    LocalHotelCandidate,
    ProviderMetaPublic,
    RefineSearchInput,
    RefineSearchOutput,
    SearchDestinationLiveInput,
    SearchDestinationLiveOutput,
    SearchFlightsInput,
    SearchFlightsOutput,
    SearchHotelsInput,
    SearchHotelsOutput,
    SearchRunState,
    ShortlistWithPricesInput,
    ShortlistWithPricesOutput,
)

log = get_logger("travel_catalog.mcp")


@dataclass(slots=True)
class ToolContext:
    """Per-call MCP context. The Agent API supplies these; missing fields
    are filled with synthetic ids so audit writes never fail."""

    conversation_id: str
    turn_id: str
    tool_call_id: str
    audit_id: str
    principal: AuthPrincipal

    @classmethod
    def from_envelope(cls, body: dict[str, Any]) -> ToolContext:
        from .authz import parse_principal

        return cls(
            conversation_id=body.get("conversation_id", ""),
            turn_id=body.get("turn_id", ""),
            tool_call_id=body.get("tool_call_id", f"tc_{uuid.uuid4().hex}"),
            audit_id=body.get("audit_id", f"aud_{uuid.uuid4().hex}"),
            principal=parse_principal(body.get("auth")),
        )


class ToolDenied(Exception):
    def __init__(self, decision: AuthDecision):
        super().__init__(decision.reason)
        self.decision = decision


class ToolError(Exception):
    def __init__(self, code: str, message: str, retriable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retriable = retriable


# --- shared helpers -------------------------------------------------------


def _strip_provider_secrets(offer: dict[str, Any]) -> dict[str, Any]:
    """Defense in depth: never let `raw_payload_ref` or internal cost
    fields leave the service even if a callee forgot to omit them.
    """
    pm = offer.get("provider_meta")
    if isinstance(pm, dict):
        pm.pop("raw_payload_ref", None)
    if "internal_cost_amount" in offer:
        offer.pop("internal_cost_amount", None)
    return offer


# Field names we never want to surface on the hotel-search MCP boundary.
# Drawn from the strip rules in `mcp_hotel_tools.json` and the
# `NormalizedOffer.provider_meta_raw` doc-string.
_PROVIDER_SECRET_FIELDS: frozenset[str] = frozenset(
    {
        "srk",
        "tokens",
        "package_token",
        "packageToken",
        "package_tokens",
        "supplier",
        "supplier_id",
        "supplierId",
        "supplier_name",
        "supplierName",
        "provider_run_ref",
        "provider_tokens",
        "internal_cost",
        "internal_cost_amount",
        "internal_cost_currency",
        "cost_margin",
        "margin",
        "raw_payload_ref",
        "provider_meta_raw",
    }
)


def _strip_hotels_provider_secrets(payload: dict[str, Any]) -> dict[str, Any]:
    """Recursively drop hotel-search provider secrets from ``payload``.

    Operates in-place on a fresh copy (we never mutate caller data) and
    returns the cleaned dict. Used by every catalog.* hotel tool after
    the integration layer hands back ``NormalizedOffer``-shaped data.
    """

    def _walk(node: Any) -> Any:
        if isinstance(node, dict):
            out: dict[str, Any] = {}
            for k, v in node.items():
                if k in _PROVIDER_SECRET_FIELDS:
                    continue
                out[k] = _walk(v)
            return out
        if isinstance(node, list):
            return [_walk(item) for item in node]
        return node

    return _walk(payload)  # type: ignore[no-any-return]


def _authorize(
    ctx: ToolContext, *, tool: str, scope: str
) -> None:
    decision = get_backend().check(ctx.principal, tool=tool, scope=scope)
    if not decision.allowed:
        raise ToolDenied(decision)


def _write_audit(
    ctx: ToolContext,
    *,
    tool: str,
    status: str,
    started_at: datetime,
    args: dict[str, Any],
    result_summary: dict[str, Any] | None = None,
    error_code: str = "",
    error_message: str = "",
) -> None:
    completed = utc_now()
    write_audit_event(
        AuditEvent(
            audit_id=ctx.audit_id,
            source="mcp_tool",
            event=f"mcp.tool.invoked.{tool}",
            status=status,
            started_at=started_at,
            completed_at=completed,
            latency_ms=int((completed - started_at).total_seconds() * 1000),
            conversation_id=ctx.conversation_id,
            turn_id=ctx.turn_id,
            tool_call_id=ctx.tool_call_id,
            tool_name=f"catalog.{tool}",
            tool_version="v1",
            principal_kind=ctx.principal.principal_kind,
            principal_id=ctx.principal.principal_id,
            scopes=list(ctx.principal.scopes),
            error_code=error_code,
            error_message=error_message,
            args=args,
            result_summary=result_summary or {},
            metadata={"mcp_tool_call_schema": MCP_TOOL_CALL_SCHEMA},
        )
    )


# --- tools ----------------------------------------------------------------


def tool_search_hotels(
    ctx: ToolContext, raw_args: dict[str, Any], *, request_id: str
) -> SearchHotelsOutput:
    started = utc_now()
    args = SearchHotelsInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="search_hotels", scope="catalog.read")

        result = search_hotels(
            HotelSearchParams(
                destination_catalog_ref=args.destination_catalog_ref,
                check_in=args.check_in.isoformat(),
                check_out=args.check_out.isoformat(),
                travelers_count=args.travelers_count,
                rooms=args.rooms,
                hotel_class_min=args.hotel_class_min,
                must_be_refundable=args.must_be_refundable,
                max_results=args.max_results,
                currency=args.currency,
                locale=args.locale,
                max_age_seconds=args.max_age_seconds,
            )
        )

        offers = [
            CatalogOfferPublic(
                offer_id=o["offer_id"],
                product=o["product"],
                hotel=o.get("hotel"),
                flight=o.get("flight"),
                freshness=Freshness(**o["freshness"]),
                provider_meta=ProviderMetaPublic(
                    provider=o["provider_meta"]["provider"],
                    provider_offer_id=o["provider_meta"].get("provider_offer_id", ""),
                ),
            )
            for o in (_strip_provider_secrets(off) for off in result["offers"])
        ]
        out = SearchHotelsOutput(
            request_id=request_id,
            offers=offers,
            warnings=[CatalogSearchWarning(**w) for w in result["warnings"]],
            total_available=result["total_available"],
            served_from=result["served_from"],
        )
        _write_audit(
            ctx,
            tool="search_hotels",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={
                "offers_count": len(out.offers),
                "served_from": out.served_from,
                "result_schema_ref": f"{CATALOG_SCHEMA}#/$defs/CatalogSearchResponse",
            },
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="search_hotels",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={"offers_count": 0, "served_from": None},
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise


def tool_search_flights(
    ctx: ToolContext, raw_args: dict[str, Any], *, request_id: str
) -> SearchFlightsOutput:
    """Skeleton — returns an empty cache-served response until TA-006/TA-007."""
    started = utc_now()
    args = SearchFlightsInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="search_flights", scope="catalog.read")

        out = SearchFlightsOutput(
            request_id=request_id,
            offers=[],
            warnings=[
                CatalogSearchWarning(
                    code="NOT_IMPLEMENTED",
                    message="Flight search lands with TA-006 ingestion + TA-007 tools.",
                )
            ],
            total_available=0,
            served_from="cache",
        )
        _write_audit(
            ctx,
            tool="search_flights",
            status="partial",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={"offers_count": 0, "served_from": "cache"},
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="search_flights",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise


def tool_get_destination_details(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> GetDestinationDetailsOutput:
    started = utc_now()
    args = GetDestinationDetailsInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="get_destination_details", scope="catalog.read")
        details = get_destination_details(args.catalog_ref)
        if details is None:
            raise ToolError(
                code="NOT_FOUND",
                message=f"No destination with catalog_ref={args.catalog_ref}",
            )
        out = GetDestinationDetailsOutput(
            catalog_ref=details.catalog_ref,
            name=details.name,
            country_code=details.country_code,
            region=details.region,
            city=details.city,
            primary_airport_iata=details.primary_airport_iata,
            alternate_names=details.alternate_names,
        )
        _write_audit(
            ctx,
            tool="get_destination_details",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={"catalog_ref": out.catalog_ref},
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="get_destination_details",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise
    except ToolError as err:
        _write_audit(
            ctx,
            tool="get_destination_details",
            status="failed",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=err.code,
            error_message=err.message,
        )
        raise


def tool_check_price_freshness(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> CheckPriceFreshnessOutput:
    started = utc_now()
    args = CheckPriceFreshnessInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="check_price_freshness", scope="catalog.read")
        report = check_price_freshness(
            args.offer_id, max_age_seconds=args.max_age_seconds
        )
        if report is None:
            raise ToolError(
                code="NOT_FOUND",
                message=f"No snapshot for offer_id={args.offer_id}",
            )
        out = CheckPriceFreshnessOutput(
            offer_id=report.offer_id,
            is_fresh=report.is_fresh,
            captured_at=report.captured_at,
            expires_at=report.expires_at,
            source_kind=report.source_kind,
            age_seconds=report.age_seconds,
        )
        _write_audit(
            ctx,
            tool="check_price_freshness",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={"is_fresh": out.is_fresh, "age_seconds": out.age_seconds},
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="check_price_freshness",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise
    except ToolError as err:
        _write_audit(
            ctx,
            tool="check_price_freshness",
            status="failed",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=err.code,
            error_message=err.message,
        )
        raise


def tool_create_quote_request(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> CreateQuoteRequestOutput:
    """Skeleton — accepts request and queues for human handling.

    The actual booking flow lands in TA-007 / TA-011. This stub gives the
    Agent API a stable surface to call against in tests.
    """
    started = utc_now()
    args = CreateQuoteRequestInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="create_quote_request", scope="catalog.write_quote")
        out = CreateQuoteRequestOutput(
            quote_request_id=f"qr_{uuid.uuid4().hex[:16]}",
            status="queued",
            message="Quote request queued for human agent follow-up.",
        )
        _write_audit(
            ctx,
            tool="create_quote_request",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={"quote_request_id": out.quote_request_id},
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="create_quote_request",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise


def tool_handoff_to_human_agent(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> HandoffToHumanAgentOutput:
    started = utc_now()
    args = HandoffToHumanAgentInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="handoff_to_human_agent", scope="catalog.handoff")
        out = HandoffToHumanAgentOutput(
            handoff_id=f"hd_{uuid.uuid4().hex[:16]}",
            status="queued",
            estimated_wait_seconds=None,
        )
        _write_audit(
            ctx,
            tool="handoff_to_human_agent",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={"handoff_id": out.handoff_id},
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="handoff_to_human_agent",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise


# =========================================================================
# catalog.* hotel-search tools (S-004)
# =========================================================================
#
# All four share:
#   * scope ``catalog.read`` (TA-011 will subdivide if needed)
#   * ``_strip_hotels_provider_secrets`` defensive scrub on every offer
#     leaving the boundary
#   * audit row written via ``_write_audit`` with a result summary that
#     never carries the offer payload itself.


_HOTEL_NK_PREFIX = "irix:hotel:"


def _hotel_nk_to_provider_id(natural_key: str) -> str:
    """``irix:hotel:1234567`` -> ``"1234567"``. Raises ``ToolError`` on
    malformed input — the pydantic layer should have caught this already
    but we keep the defense for hand-built call paths."""
    if not natural_key.startswith(_HOTEL_NK_PREFIX):
        raise ToolError(
            code="VALIDATION",
            message=f"hotel natural_key must start with {_HOTEL_NK_PREFIX!r}: {natural_key!r}",
        )
    pid = natural_key[len(_HOTEL_NK_PREFIX) :]
    if not pid.isdigit():
        raise ToolError(
            code="VALIDATION",
            message=f"hotel natural_key suffix must be numeric: {natural_key!r}",
        )
    return pid


def _provider_id_to_hotel_nk(provider_id: str) -> str:
    return f"{_HOTEL_NK_PREFIX}{provider_id}"


def _get_hotels_search_client() -> HotelsSearchClient:
    """Resolve the configured ``HotelsSearchClient`` implementation.

    Tests register the in-memory client by overriding
    ``CATALOG_HOTELS_SEARCH_CLIENT`` either with an importable dotted
    path OR a live instance.
    """
    impl: Any = getattr(settings, "CATALOG_HOTELS_SEARCH_CLIENT", None)
    if impl is None:
        return InMemoryHotelsSearchClient()
    if isinstance(impl, str):
        cls = import_string(impl)
        return cls()  # type: ignore[no-any-return]
    if callable(impl) and not hasattr(impl, "shortlist"):
        return impl()  # type: ignore[no-any-return]
    return impl  # already an instance


def _to_client_occupancy(occ: Any) -> ClientOccupancy:
    """Pydantic -> TypedDict shape the integration layer expects."""
    return ClientOccupancy(
        leader_nationality_iso=occ.leader_nationality_iso,
        rooms=[
            {
                "adults": r.adults,
                "children_ages": list(r.children_ages),
            }
            for r in occ.rooms
        ],
        complete_offers_only=occ.complete_offers_only,
    )


def _shortlist_fingerprint(
    hotel_provider_ids: list[str],
    *,
    check_in: str,
    check_out: str,
    occupancy: Any,
    currency: str,
    selling_channel: str = "B2B",
) -> str:
    """Stable cache key. ``hotel_provider_ids`` is sorted so order doesn't
    affect the digest — the tool re-runs the shortlist for the same
    trip regardless of caller hotel ordering."""
    canonical = {
        "hotel_ids": sorted(hotel_provider_ids),
        "check_in": check_in,
        "check_out": check_out,
        "currency": currency.upper(),
        "selling_channel": selling_channel,
        "occupancy": {
            "leader_nationality_iso": occupancy.leader_nationality_iso,
            "complete_offers_only": occupancy.complete_offers_only,
            "rooms": [
                {
                    "adults": r.adults,
                    "children_ages": list(r.children_ages),
                }
                for r in occupancy.rooms
            ],
        },
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha1(blob).hexdigest()  # noqa: S324 — non-crypto fingerprint


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Standard Haversine distance in km, no PostGIS."""
    r = 6371.0088
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r * c


def _bounding_box(
    latitude: float, longitude: float, radius_km: float
) -> tuple[float, float, float, float]:
    """Cheap pre-filter box for a geofence: (lat_min, lat_max, lon_min, lon_max).

    Conservative — uses a degree-per-km approximation that overshoots the
    true great-circle box. Final ranking is done in Python via Haversine.
    """
    lat_delta = radius_km / 111.0
    lon_delta = radius_km / max(
        0.1, 111.0 * math.cos(math.radians(latitude))
    )
    return (
        latitude - lat_delta,
        latitude + lat_delta,
        longitude - lon_delta,
        longitude + lon_delta,
    )


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def _live_freshness() -> CatalogFreshness:
    captured = datetime.now(tz=UTC)
    return CatalogFreshness(
        captured_at=captured.isoformat(),
        expires_at=(captured + timedelta(minutes=15)).isoformat(),
        source_kind="live",
    )


def _cache_freshness(*, source_timestamp: datetime, ttl_seconds: int) -> CatalogFreshness:
    return CatalogFreshness(
        captured_at=source_timestamp.isoformat(),
        expires_at=(source_timestamp + timedelta(seconds=ttl_seconds)).isoformat(),
        source_kind="cache",
    )


def _static_freshness() -> CatalogFreshness:
    return CatalogFreshness(
        captured_at=datetime.now(tz=UTC).isoformat(),
        source_kind="static",
    )


def _normalized_to_catalog_offer(
    n: NormalizedOffer,
    *,
    check_in: str,
    check_out: str,
    rooms: int,
    freshness: CatalogFreshness,
) -> CatalogOfferModel:
    """Build a clean ``CatalogOfferModel`` from a ``NormalizedOffer``.

    Strips supplier identity, package tokens, raw provider meta, and any
    cost-margin fields from ``provider_meta_raw`` before constructing
    ``provider_meta``.
    """
    hotel_block = CatalogHotelOffer(
        offer_id=f"off_{n.hotel_provider_id}_{freshness.captured_at[:10]}",
        name=n.name,
        location=CatalogHotelLocation(
            name=n.address,
            latitude=n.latitude,
            longitude=n.longitude,
        ),
        hotel_class=n.stars if n.stars and 1 <= n.stars <= 5 else None,
        board_basis=n.board_basis[0] if n.board_basis else None,
        check_in=date.fromisoformat(check_in) if isinstance(check_in, str) else check_in,
        check_out=(
            date.fromisoformat(check_out) if isinstance(check_out, str) else check_out
        ),
        rooms=rooms,
        price=CatalogPrice(
            amount=n.min_price_value,
            currency=n.currency,
            per="total",
            is_indicative=(freshness.source_kind == "cache"),
        ),
        refundable=n.refundable,
    )
    return CatalogOfferModel(
        offer_id=hotel_block.offer_id,
        product="hotel",
        hotel=hotel_block,
        freshness=freshness,
        provider_meta=CatalogProviderMeta(
            provider="irix",
            provider_offer_id=n.hotel_provider_id,
        ),
    )


# Re-export ``date`` so the helper above resolves to the stdlib type.
from datetime import date  # noqa: E402 — kept here to localize the import


# --- find_hotels_local ---------------------------------------------------


def _apply_destination_to_queryset(qs: Any, dest: DestinationInput) -> tuple[Any, dict | None]:
    """Filter the Hotel queryset by destination. Returns ``(queryset,
    geofence_center)`` — the second element is non-None only for
    ``geofence`` so the caller can Haversine-rank afterwards.
    """
    kind = dest.kind
    if kind == "accommodation":
        qs = qs.filter(natural_key__in=dest.accommodation or [])
        return qs, None
    if kind == "city":
        assert dest.city is not None
        qs = qs.filter(city_natural_key=dest.city.natural_key)
        return qs, None
    if kind == "location":
        # ``Location`` (sub-city) doesn't link directly to Hotel; fall
        # back to lat/long bbox using the Location's own coords if we
        # have them. The integration TA-017 hooks the join properly.
        from travel_catalog.apps.reference_data.models import Location  # noqa

        assert dest.location is not None
        try:
            loc = Location.objects.get(natural_key=dest.location.natural_key)
        except Location.DoesNotExist:
            return qs.none(), None
        if loc.latitude is None or loc.longitude is None:
            # Bound by city if we know it; else degrade to empty.
            if loc.city_natural_key:
                return qs.filter(city_natural_key=loc.city_natural_key), None
            return qs.none(), None
        radius_km = loc.search_area_km or 10.0
        lat_min, lat_max, lon_min, lon_max = _bounding_box(
            loc.latitude, loc.longitude, radius_km
        )
        qs = qs.filter(
            latitude__gte=lat_min,
            latitude__lte=lat_max,
            longitude__gte=lon_min,
            longitude__lte=lon_max,
        )
        return qs, {
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "radius_km": radius_km,
        }
    if kind == "region":
        from travel_catalog.apps.reference_data.models import Region  # noqa

        assert dest.region is not None
        try:
            region = Region.objects.get(natural_key=dest.region.natural_key)
        except Region.DoesNotExist:
            return qs.none(), None
        if region.country_natural_key:
            return qs.filter(country_natural_key=region.country_natural_key), None
        return qs.none(), None
    if kind == "geofence":
        assert dest.geofence is not None
        g = dest.geofence
        lat_min, lat_max, lon_min, lon_max = _bounding_box(
            g.latitude, g.longitude, g.radius_km
        )
        qs = qs.filter(
            latitude__gte=lat_min,
            latitude__lte=lat_max,
            longitude__gte=lon_min,
            longitude__lte=lon_max,
        )
        return qs, {
            "latitude": g.latitude,
            "longitude": g.longitude,
            "radius_km": g.radius_km,
        }
    raise ToolError(code="VALIDATION", message=f"unknown destination kind: {kind!r}")


def tool_find_hotels_local(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> FindHotelsLocalOutput:
    started = utc_now()
    args = FindHotelsLocalInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="find_hotels_local", scope="catalog.read")

        from travel_catalog.apps.reference_data.models import Hotel  # noqa

        qs = Hotel.objects.all()
        qs, center = _apply_destination_to_queryset(qs, args.destination)

        if args.min_class is not None:
            qs = qs.filter(hotel_class__gte=args.min_class)
        if args.max_class is not None:
            qs = qs.filter(hotel_class__lte=args.max_class)
        if args.name_contains:
            qs = qs.filter(name__icontains=args.name_contains)

        # facility / category joins land with TA-017. Until then we
        # silently ignore the filter rather than failing the call — the
        # output ``facility_summary`` / ``category_summary`` stays empty.
        # (Documented in `mcp_hotel_tools.json` description.)

        # Materialize, then haversine-rank if we have a center; we do
        # this in Python so we don't depend on PostGIS.
        rows = list(qs.values(
            "natural_key",
            "name",
            "hotel_class",
            "country_natural_key",
            "city_natural_key",
            "latitude",
            "longitude",
        ))

        if center is not None:
            ranked: list[tuple[float, dict]] = []
            for r in rows:
                if r["latitude"] is None or r["longitude"] is None:
                    continue
                d = _haversine_km(
                    center["latitude"],
                    center["longitude"],
                    r["latitude"],
                    r["longitude"],
                )
                if d <= center["radius_km"]:
                    ranked.append((d, r))
            ranked.sort(key=lambda pair: pair[0])
            total = len(ranked)
            paged = ranked[
                (args.page - 1) * args.page_size : args.page * args.page_size
            ]
            candidates = [
                LocalHotelCandidate(
                    hotel_natural_key=r["natural_key"],
                    name=r["name"],
                    stars=r["hotel_class"],
                    country_natural_key=r["country_natural_key"],
                    city_natural_key=r["city_natural_key"],
                    latitude=r["latitude"],
                    longitude=r["longitude"],
                    facility_summary=[],
                    category_summary=[],
                    distance_km=round(d, 3),
                )
                for d, r in paged
            ]
        else:
            total = qs.count()
            paged_rows = rows[
                (args.page - 1) * args.page_size : args.page * args.page_size
            ]
            candidates = [
                LocalHotelCandidate(
                    hotel_natural_key=r["natural_key"],
                    name=r["name"],
                    stars=r["hotel_class"],
                    country_natural_key=r["country_natural_key"],
                    city_natural_key=r["city_natural_key"],
                    latitude=r["latitude"],
                    longitude=r["longitude"],
                    facility_summary=[],
                    category_summary=[],
                    distance_km=None,
                )
                for r in paged_rows
            ]

        out = FindHotelsLocalOutput(
            candidates=candidates,
            page=args.page,
            page_size=args.page_size,
            total=total,
            has_more=(args.page * args.page_size) < total,
            freshness=_static_freshness(),
        )
        _write_audit(
            ctx,
            tool="find_hotels_local",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={
                "candidates_count": len(out.candidates),
                "total": out.total,
                "destination_kind": args.destination.kind,
            },
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="find_hotels_local",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise
    except ToolError as err:
        _write_audit(
            ctx,
            tool="find_hotels_local",
            status="failed",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=err.code,
            error_message=err.message,
        )
        raise


# --- shortlist_with_prices -----------------------------------------------


def _persist_offer_snapshot(
    *,
    provider: str,
    fingerprint: str,
    hotel_natural_key: str,
    offer_model: CatalogOfferModel,
    normalized: NormalizedOffer,
    search_run_row: Any | None,
    ttl_seconds: int,
) -> None:
    """Idempotent upsert into ``catalog_offer_snapshots``.

    Uses ``(provider, natural_key)`` as the dedup key. The
    ``offer_payload_json`` is already stripped of provider secrets.
    """
    from travel_catalog.apps.reference_data.models import (  # noqa
        CatalogOfferSnapshot,
    )

    natural_key = f"{provider}:offer:{fingerprint}:{normalized.hotel_provider_id}"
    now = datetime.now(tz=UTC)
    CatalogOfferSnapshot.objects.update_or_create(
        provider=provider,
        natural_key=natural_key,
        defaults={
            "hotel_natural_key": hotel_natural_key,
            "search_run": search_run_row,
            "fingerprint": fingerprint,
            "currency": offer_model.hotel.price.currency if offer_model.hotel else "USD",
            "min_price_value": normalized.min_price_value,
            "board_basis": (normalized.board_basis[0] if normalized.board_basis else None),
            "refundable": normalized.refundable,
            "room_mix_json": list(normalized.room_mix),
            "offer_payload_json": offer_model.model_dump(mode="json"),
            "freshness_json": offer_model.freshness.model_dump(mode="json"),
            "source_timestamp": now,
            "expires_at": now + timedelta(seconds=ttl_seconds),
        },
    )


def tool_shortlist_with_prices(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> ShortlistWithPricesOutput:
    started = utc_now()
    args = ShortlistWithPricesInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="shortlist_with_prices", scope="catalog.read")

        provider_ids = [_hotel_nk_to_provider_id(k) for k in args.hotel_natural_keys]
        fingerprint = _shortlist_fingerprint(
            provider_ids,
            check_in=args.check_in.isoformat(),
            check_out=args.check_out.isoformat(),
            occupancy=args.occupancy,
            currency=args.currency,
        )

        # 1) Cache lookup per hotel.
        cached_offers: dict[str, CatalogOfferModel] = {}
        for pid in provider_ids:
            hit = offer_cache.get_offer_by_fingerprint(fingerprint, pid)
            if hit is not None:
                cached_offers[pid] = hit

        misses = [pid for pid in provider_ids if pid not in cached_offers]

        # 2) Live call for misses.
        live_results: list[NormalizedOffer] = []
        no_availability_ids: list[str] = []
        warnings: list[str] = []
        live_calls = 0
        if misses:
            client = _get_hotels_search_client()
            req = ShortlistRequest(
                hotel_provider_ids=misses,
                check_in=args.check_in,
                check_out=args.check_out,
                occupancy=_to_client_occupancy(args.occupancy),
                currency=args.currency,
                timeout_seconds=args.timeout_seconds,
            )
            resp = client.shortlist(req)
            live_results = list(resp.offers)
            no_availability_ids = list(resp.no_availability)
            warnings.extend(resp.warnings)
            live_calls = 1

        # 3) Build CatalogOffer models from live results + persist.
        rooms_count = len(args.occupancy.rooms)
        live_freshness = _live_freshness()
        live_offer_models: dict[str, CatalogOfferModel] = {}
        for n in live_results:
            stripped_meta = _strip_hotels_provider_secrets(dict(n.provider_meta_raw))
            offer = _normalized_to_catalog_offer(
                n,
                check_in=args.check_in.isoformat(),
                check_out=args.check_out.isoformat(),
                rooms=rooms_count,
                freshness=live_freshness,
            )
            # Defense in depth — re-strip after model_dump roundtrip.
            cleaned = _strip_hotels_provider_secrets(offer.model_dump(mode="json"))
            offer = CatalogOfferModel.model_validate(cleaned)
            live_offer_models[n.hotel_provider_id] = offer

            offer_cache.set_offer(fingerprint, n.hotel_provider_id, offer)
            try:
                _persist_offer_snapshot(
                    provider="irix",
                    fingerprint=fingerprint,
                    hotel_natural_key=_provider_id_to_hotel_nk(n.hotel_provider_id),
                    offer_model=offer,
                    normalized=n,
                    search_run_row=None,
                    ttl_seconds=offer_cache.DEFAULT_OFFER_TTL_SECONDS,
                )
            except Exception as exc:  # pragma: no cover - DB shape issue
                log.warning("offer_snapshot_persist_failed", error=str(exc))

        # 4) Assemble in input order, applying post-filters.
        nights = max(1, (args.check_out - args.check_in).days)
        final_offers: list[CatalogOfferModel] = []
        no_avail_set = set(no_availability_ids)
        no_availability_nk: list[str] = []
        for pid, nk in zip(provider_ids, args.hotel_natural_keys, strict=True):
            offer = cached_offers.get(pid) or live_offer_models.get(pid)
            if offer is None:
                if pid in no_avail_set or pid in (
                    n.hotel_provider_id for n in live_results
                ):
                    no_availability_nk.append(nk)
                else:
                    no_availability_nk.append(nk)
                continue
            # Post-filters
            if args.refundable_only and offer.hotel and offer.hotel.refundable is False:
                continue
            if args.board_basis and offer.hotel and offer.hotel.board_basis:
                if offer.hotel.board_basis not in args.board_basis:
                    continue
            if args.max_price_per_night and offer.hotel:
                per_night = offer.hotel.price.amount / nights
                if per_night > args.max_price_per_night:
                    continue
            final_offers.append(offer)

        # 5) Pick freshness summary: live if any live, else cache.
        if live_calls > 0 and final_offers:
            summary_fresh = live_freshness
        elif cached_offers:
            summary_fresh = _cache_freshness(
                source_timestamp=datetime.now(tz=UTC),
                ttl_seconds=offer_cache.DEFAULT_OFFER_TTL_SECONDS,
            )
        else:
            summary_fresh = live_freshness

        offer_cache.remember_fingerprint(fingerprint, provider_ids)

        out = ShortlistWithPricesOutput(
            offers=final_offers,
            requested_count=len(provider_ids),
            returned_count=len(final_offers),
            no_availability=no_availability_nk,
            cached_hits=len(cached_offers),
            live_calls=live_calls,
            freshness=summary_fresh,
            warnings=warnings,
        )
        _write_audit(
            ctx,
            tool="shortlist_with_prices",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={
                "requested_count": out.requested_count,
                "returned_count": out.returned_count,
                "cached_hits": out.cached_hits,
                "live_calls": out.live_calls,
                "fingerprint": fingerprint,
            },
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="shortlist_with_prices",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise
    except ToolError as err:
        _write_audit(
            ctx,
            tool="shortlist_with_prices",
            status="failed",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=err.code,
            error_message=err.message,
        )
        raise


# --- search_destination_live ---------------------------------------------


def _resolve_nationality(iso: str) -> int | None:
    """Map ISO 3166-1 alpha-2 -> IRIX nationality numeric id.

    Returns ``None`` if no reference row exists; the caller decides
    whether to fail-loud or fall back.
    """
    from travel_catalog.apps.reference_data.models import Nationality  # noqa

    try:
        n = Nationality.objects.get(iso=iso, provider="irix")
    except Nationality.DoesNotExist:
        return None
    if n.provider_id and n.provider_id.isdigit():
        return int(n.provider_id)
    # Some rows store provider_id non-numerically; we accept the row
    # exists but can't translate.
    return None


def _destination_to_summary(dest: DestinationInput) -> dict[str, Any]:
    """Sanitized snapshot of the destination for the persisted run row."""
    kind = dest.kind
    if kind == "accommodation":
        return {"kind": kind, "natural_keys": list(dest.accommodation or [])}
    if kind == "city":
        return {"kind": kind, "natural_key": dest.city.natural_key}  # type: ignore[union-attr]
    if kind == "location":
        return {"kind": kind, "natural_key": dest.location.natural_key}  # type: ignore[union-attr]
    if kind == "region":
        return {"kind": kind, "natural_key": dest.region.natural_key}  # type: ignore[union-attr]
    if kind == "geofence":
        g = dest.geofence  # type: ignore[union-attr]
        return {
            "kind": kind,
            "latitude": g.latitude,
            "longitude": g.longitude,
            "radius_km": g.radius_km,
        }
    raise ToolError(code="VALIDATION", message=f"unknown destination kind: {kind!r}")


def tool_search_destination_live(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> SearchDestinationLiveOutput:
    started = utc_now()
    args = SearchDestinationLiveInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="search_destination_live", scope="catalog.read")

        # Step 1: resolve leader nationality. Missing => 400-style error.
        nat_id = _resolve_nationality(args.occupancy.leader_nationality_iso)
        if nat_id is None:
            raise ToolError(
                code="NATIONALITY_NOT_FOUND",
                message=(
                    "No IRIX nationality mapping for "
                    f"{args.occupancy.leader_nationality_iso!r}; the "
                    "leader_nationality_iso must exist in catalog_nationalities."
                ),
            )

        # Step 2: kick off the live search.
        client = _get_hotels_search_client()
        req = SearchRequest(
            destination=_destination_input_to_typed_dict(args.destination),
            check_in=args.check_in,
            check_out=args.check_out,
            occupancy=_to_client_occupancy(args.occupancy),
            currency=args.currency,
            language=args.language,
            timeout_seconds=args.timeout_seconds,
        )
        handle = client.start_search(req)

        # Step 3: mint catalog_run_id and persist the run row.
        catalog_run_id = str(uuid.uuid4())
        fingerprint = _shortlist_fingerprint(
            [],  # destination search — no hotel list
            check_in=args.check_in.isoformat(),
            check_out=args.check_out.isoformat(),
            occupancy=args.occupancy,
            currency=args.currency,
        )
        params_snapshot = {
            "destination": _destination_to_summary(args.destination),
            "check_in": args.check_in.isoformat(),
            "check_out": args.check_out.isoformat(),
            "currency": args.currency,
            "language": args.language,
            "sort": args.sort,
            "occupancy": {
                "leader_nationality_iso": args.occupancy.leader_nationality_iso,
                "rooms": [
                    {"adults": r.adults, "children_ages": list(r.children_ages)}
                    for r in args.occupancy.rooms
                ],
                "complete_offers_only": args.occupancy.complete_offers_only,
            },
        }
        run_row = _create_search_run_row(
            catalog_run_id=catalog_run_id,
            fingerprint=fingerprint,
            parameters_json=params_snapshot,
            handle=handle,
        )

        # Step 4: optionally poll until ready.
        final_handle = handle
        if args.wait_for_ready and handle.status not in {
            "ready", "stopped", "failed", "expired"
        }:
            deadline = time.monotonic() + args.timeout_seconds
            while time.monotonic() < deadline:
                final_handle = client.poll_search(final_handle)
                if final_handle.status in {"ready", "stopped", "failed", "expired"}:
                    break
                time.sleep(0.5)
            _update_search_run_row(run_row, final_handle)

        # Step 5: optionally fetch first page of partial offers.
        partial: list[CatalogOfferModel] = []
        if final_handle.status == "ready":
            try:
                page = client.get_results(
                    final_handle,
                    filters=None,
                    sort=args.sort,
                    page=1,
                    page_size=20,
                    currency=args.currency,
                )
            except Exception as exc:  # pragma: no cover - integration only
                log.warning("partial_results_fetch_failed", error=str(exc))
                page = None
            if page is not None:
                live_fresh = _live_freshness()
                for n in page.offers:
                    offer = _normalized_to_catalog_offer(
                        n,
                        check_in=args.check_in.isoformat(),
                        check_out=args.check_out.isoformat(),
                        rooms=len(args.occupancy.rooms),
                        freshness=live_fresh,
                    )
                    cleaned = _strip_hotels_provider_secrets(offer.model_dump(mode="json"))
                    offer = CatalogOfferModel.model_validate(cleaned)
                    partial.append(offer)
                    try:
                        _persist_offer_snapshot(
                            provider="irix",
                            fingerprint=fingerprint,
                            hotel_natural_key=_provider_id_to_hotel_nk(n.hotel_provider_id),
                            offer_model=offer,
                            normalized=n,
                            search_run_row=run_row,
                            ttl_seconds=offer_cache.DEFAULT_OFFER_TTL_SECONDS,
                        )
                    except Exception as exc:  # pragma: no cover - DB shape
                        log.warning("partial_snapshot_persist_failed", error=str(exc))

        # Step 6: build the safe run state and cache it (strips srk/tokens).
        run_state = SearchRunState(
            search_run_id=catalog_run_id,
            status=final_handle.status,
            progress_percent=final_handle.progress_percent,
            total_hotels=final_handle.total_hotels,
            total_offers=final_handle.total_offers,
            expires_at=final_handle.expires_at,
        )
        offer_cache.set_search_run_state(run_state)

        out = SearchDestinationLiveOutput(
            run=run_state,
            partial_offers=partial,
            freshness=_live_freshness(),
        )
        _write_audit(
            ctx,
            tool="search_destination_live",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={
                "catalog_run_id": catalog_run_id,
                "status": final_handle.status,
                "partial_count": len(partial),
                "fingerprint": fingerprint,
                # NOTE: provider_run_ref intentionally omitted from audit
                # result_summary — it's only in the run row.
            },
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="search_destination_live",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise
    except ToolError as err:
        _write_audit(
            ctx,
            tool="search_destination_live",
            status="failed",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=err.code,
            error_message=err.message,
        )
        raise


def _destination_input_to_typed_dict(dest: DestinationInput) -> dict[str, Any]:
    """Convert the pydantic destination into the TypedDict the integration
    boundary expects."""
    kind = dest.kind
    if kind == "accommodation":
        return {"accommodation": list(dest.accommodation or [])}
    if kind == "city":
        return {"city": {"natural_key": dest.city.natural_key}}  # type: ignore[union-attr]
    if kind == "location":
        return {"location": {"natural_key": dest.location.natural_key}}  # type: ignore[union-attr]
    if kind == "region":
        return {"region": {"natural_key": dest.region.natural_key}}  # type: ignore[union-attr]
    if kind == "geofence":
        g = dest.geofence  # type: ignore[union-attr]
        return {
            "geofence": {
                "latitude": g.latitude,
                "longitude": g.longitude,
                "radius_km": g.radius_km,
            }
        }
    raise ToolError(code="VALIDATION", message=f"unknown destination kind: {kind!r}")


def _create_search_run_row(
    *,
    catalog_run_id: str,
    fingerprint: str,
    parameters_json: dict[str, Any],
    handle: SearchRunHandle,
) -> Any:
    from travel_catalog.apps.reference_data.models import CatalogSearchRun  # noqa

    now = datetime.now(tz=UTC)
    try:
        expires = datetime.fromisoformat(handle.expires_at)
    except Exception:
        expires = now + timedelta(minutes=30)
    with transaction.atomic():
        row = CatalogSearchRun.objects.create(
            provider="irix",
            catalog_run_id=catalog_run_id,
            fingerprint=fingerprint,
            parameters_json=parameters_json,
            status=handle.status,
            provider_run_ref=handle.provider_run_ref,
            provider_tokens_json=dict(handle.provider_tokens),
            progress_percent=handle.progress_percent,
            total_hotels=handle.total_hotels,
            total_offers=handle.total_offers,
            started_at=now,
            expires_at=expires,
        )
    return row


def _update_search_run_row(row: Any, handle: SearchRunHandle) -> None:
    row.status = handle.status
    row.progress_percent = handle.progress_percent
    row.total_hotels = handle.total_hotels
    row.total_offers = handle.total_offers
    row.provider_tokens_json = dict(handle.provider_tokens)
    if handle.status in {"ready", "stopped", "failed", "expired"}:
        row.finished_at = datetime.now(tz=UTC)
    row.save()


# --- refine_search -------------------------------------------------------


def _refine_filters_from_input(args: RefineSearchInput) -> RefinedFilters | None:
    if args.filters is None:
        return None
    f = args.filters
    return RefinedFilters(
        price_min=f.price_range.min if f.price_range else None,
        price_max=f.price_range.max if f.price_range else None,
        geofence=(
            {
                "latitude": f.geofence.latitude,
                "longitude": f.geofence.longitude,
                "radius_km": f.geofence.radius_km,
            }
            if f.geofence
            else None
        ),
        facility_ids=list(f.facility_ids),
        category_ids=list(f.category_ids),
        type_ids=list(f.type_ids),
        board_basis=list(f.board_basis),
        refundable_only=f.refundable_only,
        classifications=list(f.classifications),
        name_contains=f.name_contains,
    )


def tool_refine_search(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> RefineSearchOutput:
    started = utc_now()
    args = RefineSearchInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="refine_search", scope="catalog.read")

        from travel_catalog.apps.reference_data.models import CatalogSearchRun  # noqa

        try:
            run_row = CatalogSearchRun.objects.get(catalog_run_id=args.search_run_id)
        except CatalogSearchRun.DoesNotExist as exc:
            raise ToolError(
                code="NOT_FOUND",
                message=f"No catalog search run with search_run_id={args.search_run_id}",
            ) from exc

        handle = SearchRunHandle(
            catalog_run_id=run_row.catalog_run_id,
            status=run_row.status,
            progress_percent=run_row.progress_percent,
            total_hotels=run_row.total_hotels,
            total_offers=run_row.total_offers,
            expires_at=run_row.expires_at.isoformat(),
            provider_run_ref=run_row.provider_run_ref,
            provider_tokens=dict(run_row.provider_tokens_json or {}),
        )

        client = _get_hotels_search_client()
        page = client.get_results(
            handle,
            filters=_refine_filters_from_input(args),
            sort=args.sort,
            page=args.page,
            page_size=args.page_size,
            currency="USD",  # currency travels via the original run params
        )

        # The parameters_json snapshot stores currency + dates; use them
        # to rebuild offer freshness.
        params = run_row.parameters_json or {}
        check_in = params.get("check_in", _now_iso()[:10])
        check_out = params.get("check_out", _now_iso()[:10])
        rooms_count = len((params.get("occupancy") or {}).get("rooms", [])) or 1
        live_fresh = _live_freshness()
        offers: list[CatalogOfferModel] = []
        for n in page.offers:
            offer = _normalized_to_catalog_offer(
                n,
                check_in=check_in,
                check_out=check_out,
                rooms=rooms_count,
                freshness=live_fresh,
            )
            cleaned = _strip_hotels_provider_secrets(offer.model_dump(mode="json"))
            offer = CatalogOfferModel.model_validate(cleaned)
            offers.append(offer)
            try:
                _persist_offer_snapshot(
                    provider="irix",
                    fingerprint=run_row.fingerprint,
                    hotel_natural_key=_provider_id_to_hotel_nk(n.hotel_provider_id),
                    offer_model=offer,
                    normalized=n,
                    search_run_row=run_row,
                    ttl_seconds=offer_cache.DEFAULT_OFFER_TTL_SECONDS,
                )
            except Exception as exc:  # pragma: no cover - DB shape
                log.warning("refine_snapshot_persist_failed", error=str(exc))

        out = RefineSearchOutput(
            offers=offers,
            page=page.page,
            page_size=page.page_size,
            total=page.total,
            has_more=page.has_more,
            freshness=live_fresh,
        )
        _write_audit(
            ctx,
            tool="refine_search",
            status="succeeded",
            started_at=started,
            args=args.model_dump(mode="json"),
            result_summary={
                "returned_count": len(offers),
                "total": page.total,
                "search_run_id": args.search_run_id,
                "page": page.page,
            },
        )
        return out
    except ToolDenied as denied:
        _write_audit(
            ctx,
            tool="refine_search",
            status="denied",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=denied.decision.error_code or "AUTH_DENIED",
            error_message=denied.decision.reason,
        )
        raise
    except ToolError as err:
        _write_audit(
            ctx,
            tool="refine_search",
            status="failed",
            started_at=started,
            args=args.model_dump(mode="json"),
            error_code=err.code,
            error_message=err.message,
        )
        raise


# --- registry -------------------------------------------------------------


TOOL_REGISTRY: dict[str, dict[str, Any]] = {
    "search_hotels": {
        "input_schema": SearchHotelsInput,
        "output_schema": SearchHotelsOutput,
        "args_schema_ref": f"{CATALOG_SCHEMA}#/$defs/CatalogSearchRequest",
        "result_schema_ref": f"{CATALOG_SCHEMA}#/$defs/CatalogSearchResponse",
    },
    "search_flights": {
        "input_schema": SearchFlightsInput,
        "output_schema": SearchFlightsOutput,
        "args_schema_ref": f"{CATALOG_SCHEMA}#/$defs/FlightSearchCriteria",
        "result_schema_ref": f"{CATALOG_SCHEMA}#/$defs/CatalogSearchResponse",
    },
    "get_destination_details": {
        "input_schema": GetDestinationDetailsInput,
        "output_schema": GetDestinationDetailsOutput,
        "args_schema_ref": f"{CATALOG_SCHEMA}#/$defs/Location",
        "result_schema_ref": f"{CATALOG_SCHEMA}#/$defs/Location",
    },
    "check_price_freshness": {
        "input_schema": CheckPriceFreshnessInput,
        "output_schema": CheckPriceFreshnessOutput,
        "args_schema_ref": f"{CATALOG_SCHEMA}#/$defs/Freshness",
        "result_schema_ref": f"{CATALOG_SCHEMA}#/$defs/Freshness",
    },
    "create_quote_request": {
        "input_schema": CreateQuoteRequestInput,
        "output_schema": CreateQuoteRequestOutput,
        "args_schema_ref": f"{CATALOG_SCHEMA}#/$defs/CatalogOffer",
        "result_schema_ref": f"{MCP_TOOL_CALL_SCHEMA}",
    },
    "handoff_to_human_agent": {
        "input_schema": HandoffToHumanAgentInput,
        "output_schema": HandoffToHumanAgentOutput,
        "args_schema_ref": f"{MCP_TOOL_CALL_SCHEMA}",
        "result_schema_ref": f"{MCP_TOOL_CALL_SCHEMA}",
    },
    "find_hotels_local": {
        "input_schema": FindHotelsLocalInput,
        "output_schema": FindHotelsLocalOutput,
        "args_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.find_hotels_local/input",
        "result_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.find_hotels_local/output",
    },
    "shortlist_with_prices": {
        "input_schema": ShortlistWithPricesInput,
        "output_schema": ShortlistWithPricesOutput,
        "args_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.shortlist_with_prices/input",
        "result_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.shortlist_with_prices/output",
    },
    "search_destination_live": {
        "input_schema": SearchDestinationLiveInput,
        "output_schema": SearchDestinationLiveOutput,
        "args_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.search_destination_live/input",
        "result_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.search_destination_live/output",
    },
    "refine_search": {
        "input_schema": RefineSearchInput,
        "output_schema": RefineSearchOutput,
        "args_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.refine_search/input",
        "result_schema_ref": f"{MCP_HOTEL_TOOLS_SCHEMA}#/tools/catalog.refine_search/output",
    },
    "find_flights_live": {
        "input_schema": FindFlightsLiveInput,
        "output_schema": FindFlightsLiveOutput,
        # No dedicated MCP-flights JSON schema yet; advertise the
        # catalog.v1 envelope as the closest existing public surface.
        "args_schema_ref": f"{CATALOG_SCHEMA}#/$defs/FlightSearchCriteria",
        "result_schema_ref": f"{CATALOG_SCHEMA}#/$defs/CatalogSearchResponse",
    },
    "resolve_destination": {
        # Free-text → catalog city natural_key + IATA. No dedicated
        # JSON schema yet; pydantic validation in the dispatcher is the
        # contract.
        "input_schema": None,
        "output_schema": None,
        "args_schema_ref": f"{CATALOG_SCHEMA}#/$defs/Location",
        "result_schema_ref": f"{CATALOG_SCHEMA}#/$defs/Location",
    },
}


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


# --- find_flights_live ------------------------------------------------------
#
# Real synchronous IRIX flights search. Mirrors the structure of
# tool_find_hotels_local: validate → authorize → call integration →
# audit → strip → return. Errors (auth, bad request, network) are
# converted to ToolError so the MCP layer wraps them cleanly without
# orphaning a tool_call_id in the agent's history.


def tool_find_flights_live(
    ctx: ToolContext, raw_args: dict[str, Any]
) -> "FindFlightsLiveOutput":  # noqa: F821 — forward ref to schemas.py
    from travel_catalog.integrations.irix import flights as irix_flights
    from travel_catalog.integrations.irix.client import IrixBadRequestError
    from travel_catalog.integrations.irix.nationality_resolver import (
        NationalityResolutionError,
        resolve_iso_to_irix_nationality,
    )

    from .schemas import (
        FindFlightsFlight,
        FindFlightsLiveInput,
        FindFlightsLiveOutput,
    )

    started = utc_now()
    payload = FindFlightsLiveInput.model_validate(raw_args)
    _authorize(ctx, tool="find_flights_live", scope="catalog.read")

    # Nationality resolution — IRIX rejects searches when the leader
    # nationality is unknown to it; surface a 400-ish error rather than
    # silently defaulting (pricing varies by nationality).
    try:
        nationality_id = resolve_iso_to_irix_nationality(payload.leader_nationality_iso)
    except NationalityResolutionError as exc:
        raise ToolError(
            code="VALIDATION",
            message=f"unknown leader_nationality_iso={payload.leader_nationality_iso!r}: {exc}",
            retriable=False,
        ) from exc

    warnings: list[str] = []
    try:
        normalized = irix_flights.search_flights(
            origin_iata=payload.origin_iata,
            destination_iata=payload.destination_iata,
            depart_date=payload.depart_date,
            return_date=payload.return_date,
            adults=payload.adults,
            children=payload.children,
            nationality_id=nationality_id,
            cabin=payload.cabin,
            timeout_seconds=payload.timeout_seconds,
            max_results=payload.max_results,
        )
    except IrixBadRequestError as exc:
        # IRIX validation errors (bad airport code, invalid date, etc.)
        # — bubble as a soft tool error so the agent can suggest an
        # adjustment instead of crashing the turn.
        raise ToolError(
            code="UPSTREAM_BAD_REQUEST",
            message=str(exc),
            retriable=False,
        ) from exc
    except Exception as exc:  # noqa: BLE001 — log + surface as soft failure
        raise ToolError(
            code="UPSTREAM_ERROR",
            message=f"{type(exc).__name__}: {exc}",
            retriable=True,
        ) from exc

    out_rows = [FindFlightsFlight.model_validate(n.to_jsonable()) for n in normalized]
    out = FindFlightsLiveOutput(
        flights=out_rows,
        requested_count=payload.max_results,
        returned_count=len(out_rows),
        is_real=True,
        warnings=warnings,
    )
    _write_audit(
        ctx,
        tool="find_flights_live",
        status="succeeded",
        started_at=started,
        args={
            "route": f"{payload.origin_iata}->{payload.destination_iata}",
            "depart": payload.depart_date,
            "return": payload.return_date,
            "adults": payload.adults,
            "children": payload.children,
        },
        result_summary={"returned_count": len(out_rows)},
    )
    return out


# --- resolve_destination ---------------------------------------------------
#
# Free-text → catalog city natural_key + IATA. The agent uses this for BOTH
# the destination city resolution (search_destination_live, find_hotels_local)
# AND the IATA code for find_flights_live, so a single tool replaces the
# hardcoded {Istanbul, Antalya, Dubai, Paris, London} table that used to
# silently default everything else to Istanbul.


def tool_resolve_destination(
    ctx: ToolContext, raw_args: dict[str, Any]
):  # -> ResolveDestinationOutput
    from .schemas import (
        ResolveDestinationInput,
        ResolveDestinationOutput,
        ResolvedDestinationCandidate,
    )
    # The model is named ``City`` (not ``CatalogCity``); the underlying
    # table is ``catalog_cities``. The reference-data app exposes all
    # IRIX-sourced cities including the IATA ``code`` column.
    from travel_catalog.apps.reference_data.models import City

    started = utc_now()
    args = ResolveDestinationInput.model_validate(raw_args)
    try:
        _authorize(ctx, tool="resolve_destination", scope="catalog.read")

        query = args.query.strip()
        # Tokenize and search for ANY token in the city name. Keeps the
        # match permissive enough for "Antalya AYT" (extracted by the LLM)
        # or "Barcelona, Spain" to still find BARCELONA.
        tokens = [t for t in re.split(r"[\s,;]+", query) if len(t) >= 3]
        if not tokens:
            tokens = [query]

        qs = City.objects.all()
        # Match the longest token (heuristic: city name is usually longer
        # than airport codes or country qualifiers).
        primary = sorted(tokens, key=len, reverse=True)[0]
        qs = qs.filter(name__icontains=primary)

        # Ranking: prefer exact name matches first, then prefix matches,
        # then substrings. Within each tier prefer rows with a non-null
        # IATA code, then by ascending provider_id (lower IRIX ids tend
        # to be the major/best-known cities). This prevents "Rome" →
        # PROME and "Paris" → "DISNEYLAND PARIS RAIL" misfires.
        primary_upper = primary.upper()
        # Pull a wider candidate set before re-ranking so the chosen
        # row isn't capped out of frame by `[:limit]`.
        rows = list(qs[:200])

        def _rank(r: City) -> tuple:
            name_upper = (r.name or "").upper()
            exact = 0 if name_upper == primary_upper else 1
            startswith = 0 if name_upper.startswith(primary_upper) else 1
            # Penalize rows whose name contains common "noise" qualifiers
            # — surroundings, suburbs, rail stations, regional markers.
            noise_words = (
                "SURROUNDING",
                "SUBURB",
                "RAIL",
                "AERODROME",
                "STATION",
                "PROVINCE",
                "DISNEYLAND",
                " REGION",
            )
            noisy = any(w in name_upper for w in noise_words)
            return (
                exact,
                startswith,
                1 if noisy else 0,
                0 if r.code else 1,
                int(r.provider_id or 999_999),
            )

        rows.sort(key=_rank)
        rows = rows[: args.limit]

        candidates = [
            ResolvedDestinationCandidate(
                natural_key=row.natural_key,
                name=row.name,
                iata=(row.code or None),
                country_natural_key=row.country_natural_key,
                provider_id=str(row.provider_id) if row.provider_id else None,
            )
            for row in rows
        ]
        out = ResolveDestinationOutput(
            candidates=candidates,
            matched_count=len(candidates),
        )
        _write_audit(
            ctx,
            tool="resolve_destination",
            status="succeeded",
            started_at=started,
            args={"query": query, "country_iso": args.country_iso},
            result_summary={"matched_count": len(candidates)},
        )
        return out
    except ToolDenied:
        raise
    except Exception as exc:  # noqa: BLE001
        _write_audit(
            ctx,
            tool="resolve_destination",
            status="failed",
            started_at=started,
            args={"query": args.query},
            result_summary={"error": str(exc)[:120]},
        )
        raise ToolError(code="INTERNAL", message=str(exc)) from exc
