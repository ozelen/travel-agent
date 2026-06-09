from __future__ import annotations

from django.apps import AppConfig


class ReferenceDataConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel_catalog.apps.reference_data"
    label = "reference_data"
    verbose_name = "Reference Data (ingestion targets)"
