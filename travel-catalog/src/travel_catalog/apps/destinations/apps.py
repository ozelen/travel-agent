from __future__ import annotations

from django.apps import AppConfig


class DestinationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel_catalog.apps.destinations"
    label = "destinations"
    verbose_name = "Destinations"
