"""Operational CLI scripts for the ingestion service.

Modules under this package are invoked directly (``python -m ingest.scripts.<name>``)
rather than registered as Celery tasks. They are intended for dev seeding,
one-off backfills, and ad-hoc operations that do not need broker round-trips.
"""
