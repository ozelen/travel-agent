"""E2E-ish smoke: the Celery app boots and registers the expected tasks."""

from __future__ import annotations

from ingest.app import app


def test_celery_app_registers_sync_tasks() -> None:
    names = set(app.tasks.keys())

    expected = {
        # Provider-agnostic tasks (one per Mapping-API concern).
        "ingest.tasks.sync_countries.sync_countries",
        "ingest.tasks.sync_nationalities.sync_nationalities",
        "ingest.tasks.sync_languages.sync_languages",
        "ingest.tasks.sync_cities.sync_cities",
        "ingest.tasks.sync_locations.sync_locations",
        "ingest.tasks.sync_regions.sync_regions",
        "ingest.tasks.sync_airlines.sync_airlines",
        "ingest.tasks.sync_hotels.sync_hotels",
        # IRIX-bound aliases.
        "ingest.providers.irix.tasks_irix.sync_countries_irix",
        "ingest.providers.irix.tasks_irix.sync_nationalities_irix",
        "ingest.providers.irix.tasks_irix.sync_languages_irix",
        "ingest.providers.irix.tasks_irix.sync_cities_irix",
        "ingest.providers.irix.tasks_irix.sync_locations_irix",
        "ingest.providers.irix.tasks_irix.sync_regions_irix",
        "ingest.providers.irix.tasks_irix.sync_airlines_irix",
        "ingest.providers.irix.tasks_irix.sync_hotels_irix",
        # DLQ.
        "ingest.dead_letter.handle_dead_letter",
    }

    assert expected.issubset(names), expected - names


def test_beat_schedule_present() -> None:
    schedule = app.conf.beat_schedule
    for entry in (
        "sync-countries-weekly",
        "sync-nationalities-weekly",
        "sync-languages-weekly",
        "sync-cities-daily",
        "sync-locations-daily",
        "sync-regions-daily",
        "sync-airlines-daily",
        "sync-hotels-6h",
    ):
        assert entry in schedule, entry


def test_queues_use_dead_letter_topology() -> None:
    queue_names = {q.name for q in app.conf.task_queues}
    expected = {
        "ingest.countries",
        "ingest.nationalities",
        "ingest.languages",
        "ingest.cities",
        "ingest.locations",
        "ingest.regions",
        "ingest.airlines",
        "ingest.hotels",
        "ingest.dead_letter",
    }
    assert expected.issubset(queue_names), expected - queue_names
