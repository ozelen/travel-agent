"""Celery beat schedule.

Cadence rationale (see ``docs/adapter-contract.md``):

* **Reference data — weekly** (very stable, churn measured in months):
  countries, nationalities, languages.
* **Geo + carriers — daily** (occasional adds; cheap to refresh):
  cities, locations, regions, airlines.
* **Hotels master — every 6h** (new properties and metadata edits flow
  in continuously; per-row writes are cheap).
* **Hotel details / images / descriptions — TODO**: per-hotel fan-out
  via ``/hotels/{id}/details``, ``/images``, ``/descriptions`` is
  deferred to a follow-up ticket (TA-?). The Archive endpoint
  (``read:mapping-archive``) is the right shape for a weekly full
  rebuild — also TODO.

We removed ``sync_prices`` from the beat schedule: indicative pricing is
NOT pre-ingested. Live quotes come through the Catalog MCP tool surface
(TA-007) which calls the Hotels / Flights APIs at request time.
"""

from __future__ import annotations

from celery.schedules import crontab

BEAT_SCHEDULE: dict[str, dict[str, object]] = {
    # --- weekly reference data (stable) ---------------------------------
    "sync-countries-weekly": {
        "task": "ingest.tasks.sync_countries.sync_countries",
        # Sunday 01:00 UTC — runs BEFORE cities so the FK is in place.
        "schedule": crontab(minute="0", hour="1", day_of_week="0"),
        "args": ("irix",),
        "options": {"queue": "ingest.countries"},
    },
    "sync-nationalities-weekly": {
        "task": "ingest.tasks.sync_nationalities.sync_nationalities",
        "schedule": crontab(minute="10", hour="1", day_of_week="0"),
        "args": ("irix",),
        "options": {"queue": "ingest.nationalities"},
    },
    "sync-languages-weekly": {
        "task": "ingest.tasks.sync_languages.sync_languages",
        "schedule": crontab(minute="20", hour="1", day_of_week="0"),
        "args": ("irix",),
        "options": {"queue": "ingest.languages"},
    },
    # --- daily geo + carriers -------------------------------------------
    "sync-cities-daily": {
        "task": "ingest.tasks.sync_cities.sync_cities",
        # 02:00 UTC, after countries are guaranteed loaded.
        "schedule": crontab(minute="0", hour="2"),
        "args": ("irix",),
        "options": {"queue": "ingest.cities"},
    },
    "sync-locations-daily": {
        "task": "ingest.tasks.sync_locations.sync_locations",
        # 02:30 UTC, after cities.
        "schedule": crontab(minute="30", hour="2"),
        "args": ("irix",),
        "options": {"queue": "ingest.locations"},
    },
    "sync-regions-daily": {
        "task": "ingest.tasks.sync_regions.sync_regions",
        "schedule": crontab(minute="40", hour="2"),
        "args": ("irix",),
        "options": {"queue": "ingest.regions"},
    },
    "sync-airlines-daily": {
        "task": "ingest.tasks.sync_airlines.sync_airlines",
        "schedule": crontab(minute="0", hour="3"),
        "args": ("irix",),
        "options": {"queue": "ingest.airlines"},
    },
    # --- hotels master (frequent) ---------------------------------------
    "sync-hotels-6h": {
        "task": "ingest.tasks.sync_hotels.sync_hotels",
        # Every 6h at :45 — well after the geo-FK syncs complete.
        "schedule": crontab(minute="45", hour="*/6"),
        "args": ("irix",),
        "options": {"queue": "ingest.hotels"},
    },
    # TODO (TA-?): per-hotel /details, /images, /descriptions fan-out.
    # TODO (TA-?): Archive endpoint for the weekly full rebuild.
}
