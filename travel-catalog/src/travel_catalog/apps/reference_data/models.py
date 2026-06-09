"""Reference-data ORM models — write targets for the data-ingestion loader.

These models intentionally mirror the table contract defined by
``data-ingestion/src/ingest/loaders/upsert.py`` (the SQL ``_*_SQL``
constants). Every column name, nullability, and the
``(provider, natural_key)`` unique key MUST match — the loader writes
raw SQL keyed by those names.

Conventions shared by every table here:

* ``provider`` — short identifier of the source system (e.g. ``"irix"``).
* ``natural_key`` — stable cross-provider key. See
  ``ingest/normalize/models.py`` for the ``iso:``, ``iata:``, ``lang:``
  and ``<provider>:<concern>:<id>`` patterns.
* ``provider_id`` / ``provider_url`` / ``raw_payload_ref`` — pointers
  back to the source record. ``raw_payload_ref`` is the S3 key when the
  raw blob is archived; nullable until archival is wired up.
* ``freshness`` — JSON (JSONB on Postgres) snapshot of the freshness
  envelope produced by ``ingest.freshness`` at load time. Mirrors the
  three timestamp columns for convenient SQL filters.
* ``loaded_at`` is ``auto_now=True`` so re-ingestion always bumps it.

The corresponding Django app does NOT own write paths — only the
loader writes, and the catalog MCP layer reads. Admin edits are
audited but expected to be rare (override-only).
"""

from __future__ import annotations

from django.db import models


class _ReferenceBase(models.Model):
    """Abstract — shared columns for every reference table."""

    provider = models.CharField(max_length=64, db_index=True)
    natural_key = models.CharField(max_length=255, db_index=True)

    provider_id = models.CharField(max_length=255, null=True, blank=True)
    provider_url = models.URLField(max_length=1024, null=True, blank=True)
    raw_payload_ref = models.CharField(
        max_length=512,
        null=True,
        blank=True,
        help_text="S3 key for the raw provider payload, when archived.",
    )

    freshness = models.JSONField(
        help_text="Freshness envelope snapshot at load time.",
    )
    source_timestamp = models.DateTimeField()
    loaded_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField()

    class Meta:
        abstract = True


# --- countries ------------------------------------------------------------


class Country(_ReferenceBase):
    iso = models.CharField(max_length=2, help_text="ISO 3166-1 alpha-2.")
    name = models.CharField(max_length=255)
    services = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "catalog_countries"
        verbose_name = "Country"
        verbose_name_plural = "Countries"
        ordering = ("iso",)
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_countries_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.iso} — {self.name}"


# --- nationalities --------------------------------------------------------


class Nationality(_ReferenceBase):
    iso = models.CharField(max_length=2, help_text="ISO 3166-1 alpha-2.")
    name = models.CharField(max_length=255)

    class Meta:
        db_table = "catalog_nationalities"
        verbose_name = "Nationality"
        verbose_name_plural = "Nationalities"
        ordering = ("iso",)
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_nationalities_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.iso} — {self.name}"


# --- languages ------------------------------------------------------------


class Language(_ReferenceBase):
    code = models.CharField(max_length=16, help_text="IETF-like language tag (e.g. en_GB).")
    name = models.CharField(max_length=255)

    class Meta:
        db_table = "catalog_languages"
        verbose_name = "Language"
        verbose_name_plural = "Languages"
        ordering = ("code",)
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_languages_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


# --- cities ---------------------------------------------------------------


class City(_ReferenceBase):
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=8, null=True, blank=True)
    country_natural_key = models.CharField(max_length=255, db_index=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    services = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "catalog_cities"
        verbose_name = "City"
        verbose_name_plural = "Cities"
        ordering = ("country_natural_key", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_cities_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.country_natural_key})"


# --- locations ------------------------------------------------------------


class Location(_ReferenceBase):
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=8, null=True, blank=True)
    type = models.CharField(
        max_length=32,
        help_text="Sub-city kind: airport, station, port, etc.",
    )
    city_natural_key = models.CharField(
        max_length=255, db_index=True, null=True, blank=True
    )
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    search_area_km = models.FloatField(null=True, blank=True)
    services = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "catalog_locations"
        verbose_name = "Location"
        verbose_name_plural = "Locations"
        ordering = ("city_natural_key", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_locations_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} [{self.type}]"


# --- regions --------------------------------------------------------------


class Region(_ReferenceBase):
    name = models.CharField(max_length=255)
    country_natural_key = models.CharField(
        max_length=255, db_index=True, null=True, blank=True
    )

    class Meta:
        db_table = "catalog_regions"
        verbose_name = "Region"
        verbose_name_plural = "Regions"
        ordering = ("country_natural_key", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_regions_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name}"


# --- airlines -------------------------------------------------------------


class Airline(_ReferenceBase):
    iata = models.CharField(max_length=3, help_text="IATA 2/3-char code.")
    name = models.CharField(max_length=255)
    logo_url = models.URLField(max_length=1024, null=True, blank=True)

    class Meta:
        db_table = "catalog_airlines"
        verbose_name = "Airline"
        verbose_name_plural = "Airlines"
        ordering = ("iata",)
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_airlines_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.iata} — {self.name}"


# --- hotels ---------------------------------------------------------------


class Hotel(_ReferenceBase):
    name = models.CharField(max_length=255)
    country_natural_key = models.CharField(max_length=255, db_index=True)
    city_natural_key = models.CharField(max_length=255, db_index=True)

    address = models.CharField(max_length=512, null=True, blank=True)
    telephone = models.CharField(max_length=64, null=True, blank=True)
    email = models.EmailField(max_length=255, null=True, blank=True)
    fax = models.CharField(max_length=64, null=True, blank=True)
    zip_code = models.CharField(max_length=32, null=True, blank=True)

    hotel_class = models.IntegerField(
        null=True,
        blank=True,
        help_text="Star rating 0..5 (provider-reported; validated upstream).",
    )
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    recommended = models.BooleanField(default=False)
    special_deal = models.BooleanField(default=False)

    class Meta:
        db_table = "catalog_hotels"
        verbose_name = "Hotel (reference)"
        verbose_name_plural = "Hotels (reference)"
        ordering = ("country_natural_key", "city_natural_key", "name")
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_hotels_provider_natural_key",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} [{self.natural_key}]"


# --- catalog search runs (TA-004 / S-004) --------------------------------
#
# Every live ``catalog.search_destination_live`` invocation persists one
# of these. ``provider_run_ref`` is the IRIX srk and ``provider_tokens``
# carries the {progress, results} package tokens — both are SENSITIVE and
# MUST NOT be exposed through the MCP boundary. TA-011 will wrap the
# token JSON in encryption-at-rest; for now we document that contract
# and rely on DB-level access controls.


class CatalogSearchRun(models.Model):
    """Durable record of an async catalog search run.

    Owned by ``mcp_tools.tool_search_destination_live`` and read by
    ``mcp_tools.tool_refine_search``. The ``catalog_run_id`` is the only
    handle that leaves the service.

    Sensitive columns (do NOT expose via MCP):
    * ``provider_run_ref`` — provider-side run handle (e.g. IRIX srk).
    * ``provider_tokens_json`` — provider package tokens.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        READY = "ready", "Ready"
        STOPPED = "stopped", "Stopped"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"

    provider = models.CharField(max_length=64, db_index=True)
    catalog_run_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        help_text="Opaque catalog-side handle (uuid). NOT the provider srk.",
    )
    fingerprint = models.CharField(
        max_length=64,
        db_index=True,
        help_text="sha1 of (sorted hotel ids + dates + occupancy + currency + channel).",
    )
    parameters_json = models.JSONField(
        default=dict,
        blank=True,
        help_text="Sanitized inputs (destination, dates, occupancy). No PII.",
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )

    # SENSITIVE — never exposed via MCP. TA-011 wraps these in
    # encryption-at-rest; for now we rely on row-level access.
    provider_run_ref = models.CharField(
        max_length=255,
        db_index=True,
        help_text="Provider-side run handle (IRIX srk). Internal-only.",
    )
    provider_tokens_json = models.JSONField(
        default=dict,
        blank=True,
        help_text="Provider package tokens (e.g. progress/results). Internal-only.",
    )

    progress_percent = models.IntegerField(null=True, blank=True)
    total_hotels = models.IntegerField(null=True, blank=True)
    total_offers = models.IntegerField(null=True, blank=True)

    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()

    class Meta:
        db_table = "catalog_search_runs"
        verbose_name = "Catalog search run"
        verbose_name_plural = "Catalog search runs"
        ordering = ("-started_at",)
        indexes = [
            models.Index(
                fields=("provider", "fingerprint"),
                name="idx_catsearchrun_prov_fp",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.catalog_run_id} [{self.status}]"


# --- catalog offer snapshots (TA-004 / S-004) ----------------------------


class CatalogOfferSnapshot(models.Model):
    """Idempotent record of one normalized offer slot returned by a live
    search. Keyed on ``(provider, natural_key)`` so re-runs collapse to
    one row per offer; freshness fields tell consumers whether the cache
    is still trustworthy.

    The ``offer_payload_json`` already has provider secrets stripped — it
    is the LLM-safe ``CatalogOffer`` shape produced by
    ``_strip_hotels_provider_secrets`` in ``mcp_tools/services.py``.
    """

    provider = models.CharField(max_length=64, db_index=True)
    natural_key = models.CharField(max_length=255, db_index=True)
    hotel_natural_key = models.CharField(max_length=255, db_index=True)
    search_run = models.ForeignKey(
        CatalogSearchRun,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="offer_snapshots",
    )
    fingerprint = models.CharField(max_length=64, db_index=True)
    currency = models.CharField(max_length=3)
    min_price_value = models.FloatField()
    board_basis = models.CharField(max_length=8, null=True, blank=True)
    refundable = models.BooleanField(default=False)
    room_mix_json = models.JSONField(default=list, blank=True)
    offer_payload_json = models.JSONField(
        help_text="Stripped CatalogOffer ready for MCP consumers.",
    )
    freshness_json = models.JSONField(
        help_text="Freshness envelope at snapshot time.",
    )
    source_timestamp = models.DateTimeField()
    loaded_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField()

    class Meta:
        db_table = "catalog_offer_snapshots"
        verbose_name = "Catalog offer snapshot"
        verbose_name_plural = "Catalog offer snapshots"
        ordering = ("-loaded_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "natural_key"),
                name="uniq_catalog_offer_snap_provider_natural_key",
            ),
        ]
        indexes = [
            models.Index(
                fields=("provider", "fingerprint", "hotel_natural_key"),
                name="idx_catofs_prov_fp_hotel",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.natural_key} ({self.currency} {self.min_price_value})"
