"""Pydantic v2 models for the IRIX request/response shapes we exchange.

These models live ONLY inside the IRIX integration package; they must
never appear in the protocol surface (``hotels_search_client.py``) or in
any app code under ``apps/``. The dataclasses in the protocol module are
the only types that cross the integration boundary.

All models use ``extra="ignore"`` so additive spec evolution from IRIX
(new fields, sub-objects) cannot break the request path. The shapes
match the OpenAPI spec under ``components/schemas`` in
``/tmp/irix-hotels.yaml`` — see the docstring of each class for the
spec name it mirrors.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _IrixBase(BaseModel):
    """Permissive base. IRIX response shapes routinely add fields."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


# --- OAuth ---------------------------------------------------------------


class IrixOAuthTokenResponse(_IrixBase):
    """OAuth2 client-credentials token response."""

    access_token: str
    token_type: str = "Bearer"  # noqa: S105 — OAuth field name, not a credential
    expires_in: int = Field(ge=1, description="Seconds until expiry.")
    scope: str | None = None


# --- Common sub-shapes ---------------------------------------------------


class IrixHalLink(_IrixBase):
    href: str


class IrixHalLinks(_IrixBase):
    self_: IrixHalLink | None = Field(default=None, alias="self")


class IrixGeolocation(_IrixBase):
    latitude: float | None = None
    longitude: float | None = None


class IrixPrice(_IrixBase):
    """Mirrors ``PriceType`` — the supplier minimum or per-offer price."""

    value: float | None = None
    currency: str | None = None


class IrixBoardBasisTag(_IrixBase):
    """Mirrors ``BoardBasisTagType`` — code with min-price for the basis."""

    code: str | None = None
    price: IrixPrice | None = None


class IrixNonRefundable(_IrixBase):
    """Mirrors ``NonRefundableType`` — code + min-price per refundability."""

    code: str | None = None
    price: IrixPrice | None = None


class IrixCountryRef(_IrixBase):
    id: int | None = None
    iso: str | None = None
    name: str | None = None


class IrixCityRef(_IrixBase):
    id: int | None = None
    name: str | None = None


# --- Search start request/response --------------------------------------


class IrixSearchTokens(_IrixBase):
    """Mirrors ``SearchTokensType``.

    CRITICAL: the IRIX search-start response returns ``progress`` and
    ``results`` JWTs (NOT ``async``). The ``async`` field is documented
    in the spec but is not the one consumers use — DZR's TS impl
    consistently reads ``progress`` and ``results``. We expose both keys
    so the protocol-side ``provider_tokens`` dict carries exactly the
    two strings that subsequent calls need.
    """

    progress: str
    results: str
    async_: str | None = Field(default=None, alias="async")


class IrixSearchStartResponse(_IrixBase):
    """Mirrors ``SearchCreatedResponse`` body (``SearchProgressType``).

    The response carries:

    * ``srk`` — the search-results key (lives behind ``provider_run_ref``).
    * ``status`` — one of ``IN_PROGRESS`` / ``COMPLETED`` / ``ERROR``.
    * ``progress`` — 0..100 float; spec calls it a number, IRIX sometimes
      ships it as int — pydantic coerces.
    * ``tokens`` — see :class:`IrixSearchTokens` above.
    """

    srk: str
    status: str | None = None
    progress: float | None = None
    count_offers: int | None = Field(default=None, alias="countOffers")
    count_hotels: int | None = Field(default=None, alias="countHotels")
    tokens: IrixSearchTokens


# --- Progress response ---------------------------------------------------


class IrixProgressTokens(_IrixBase):
    """Mirrors ``ProgressTokensType`` — only ``progress`` is required."""

    progress: str


class IrixProgressResponse(_IrixBase):
    """Mirrors ``ProgressResponseType``."""

    srk: str
    status: str
    progress: float = 0
    count_offers: int = Field(default=0, alias="countOffers")
    count_hotels: int = Field(default=0, alias="countHotels")
    tokens: IrixProgressTokens | None = None


# --- Offers / hotels (shared between sync + results endpoints) ----------


class IrixPackageRoomOccupancy(_IrixBase):
    adults: int | None = None
    children_ages: list[int] = Field(default_factory=list, alias="childrenAges")


class IrixPackageRoom(_IrixBase):
    """One room inside a package (occupancy + room references)."""

    occupancy: IrixPackageRoomOccupancy | None = None
    room_references: list[dict[str, Any]] = Field(
        default_factory=list, alias="roomReferences"
    )


class IrixPackagePrice(_IrixBase):
    selling: IrixPrice | None = None
    net: IrixPrice | None = None


class IrixPackage(_IrixBase):
    """Mirrors ``PackageType`` — a bookable bundle."""

    package_code: str | None = Field(default=None, alias="packageCode")
    package_token: str | None = Field(default=None, alias="packageToken")
    price: IrixPackagePrice | None = None
    package_rooms: list[IrixPackageRoom] = Field(
        default_factory=list, alias="packageRooms"
    )


class IrixPricedRoom(_IrixBase):
    """One priced room inside an offer (used to build room_mix)."""

    index: int | None = None
    name: str | None = None
    board: str | None = None
    board_basis: str | None = Field(default=None, alias="boardBasis")
    non_refundable: bool | None = Field(default=None, alias="nonRefundable")
    # IRIX returns rateTags as null on plenty of rates; accept both.
    rate_tags: list[str] | None = Field(default=None, alias="rateTags")
    price: IrixPackagePrice | None = None


class IrixProviderDetails(_IrixBase):
    """Mirrors ``ProviderDetailsType`` — supplier identity. Strip before LLM."""

    code: str | None = None
    alias: str | None = None


class IrixOffer(_IrixBase):
    """Mirrors ``OfferType``."""

    id: str | int | None = None
    recommended: bool | None = None
    special_deal: bool | None = Field(default=None, alias="specialDeal")
    min_price: IrixPrice | None = Field(default=None, alias="minPrice")
    board_basis: list[IrixBoardBasisTag] | None = Field(
        default=None, alias="boardBasis"
    )
    non_refundable: list[IrixNonRefundable] | None = Field(
        default=None, alias="nonRefundable"
    )
    rate_tags: list[str] | None = Field(default=None, alias="rateTags")
    rooms: list[IrixPricedRoom] = Field(default_factory=list)
    packages: list[IrixPackage] = Field(default_factory=list)
    system: IrixProviderDetails | None = None


class IrixHotelDetails(_IrixBase):
    """Mirrors ``HotelDetailsType`` — present when includeHotelDetails=1."""

    id: int | str | None = None
    name: str | None = None
    stars: int | None = None
    address: str | None = None
    zip_code: str | None = Field(default=None, alias="zipCode")
    country: IrixCountryRef | None = None
    city: IrixCityRef | None = None
    geolocation: IrixGeolocation | None = None
    telephone: str | None = None
    fax: str | None = None
    email: str | None = None


class IrixHotelWithOffers(_IrixBase):
    """Mirrors ``HotelWithOffersType`` (and …AndLimiterType)."""

    index: int | str | None = None
    id: int | str | None = None  # sync results sometimes use `id` not `index`
    name: str | None = None
    stars: int | None = None
    address: str | None = None
    geolocation: IrixGeolocation | None = None
    recommended: bool | None = None
    special_deal: bool | None = Field(default=None, alias="specialDeal")
    min_price: IrixPrice | None = Field(default=None, alias="minPrice")
    rate_tags: list[str] | None = Field(default=None, alias="rateTags")
    non_refundable: list[IrixNonRefundable] | None = Field(
        default=None, alias="nonRefundable"
    )
    board_basis: list[IrixBoardBasisTag] | None = Field(
        default=None, alias="boardBasis"
    )
    offers: list[IrixOffer] = Field(default_factory=list)
    details: IrixHotelDetails | None = None


# --- Sync and results envelopes -----------------------------------------


class IrixSyncResultsTokens(_IrixBase):
    """Mirrors ``SyncResultsTokensType`` — only ``results`` is guaranteed."""

    results: str | None = None


class IrixSearchSyncResponse(_IrixBase):
    """Mirrors ``SearchSyncResultsResponseType``."""

    srk: str
    tokens: IrixSyncResultsTokens | None = None
    hotels: list[IrixHotelWithOffers] = Field(default_factory=list)
    links: dict[str, Any] | None = Field(default=None, alias="_links")


class IrixSearchResultsPages(_IrixBase):
    """The ``pages`` envelope IRIX returns on the results listing.

    Example::

        "pages": {"current": 1, "total": 144, "itemsPerPage": 3, "totalItems": 431}
    """

    current: int | None = None
    total: int | None = None
    items_per_page: int | None = Field(default=None, alias="itemsPerPage")
    total_items: int | None = Field(default=None, alias="totalItems")


class IrixSearchResultsResponse(_IrixBase):
    """Response shape of ``GET /search/results/{srk}``.

    The real IRIX shape wraps pagination in a ``pages`` envelope; we keep
    the legacy flat fields too as a fallback for older response variants.
    """

    hotels: list[IrixHotelWithOffers] = Field(default_factory=list)
    pages: IrixSearchResultsPages | None = None
    # Legacy / fallback pagination fields (older response variants).
    total_items: int | None = Field(default=None, alias="totalItems")
    total: int | None = None
    page: int | None = None
    per_page: int | None = Field(default=None, alias="perPage")
    page_count: int | None = Field(default=None, alias="pageCount")
