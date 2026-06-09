from __future__ import annotations

from django.apps import AppConfig


class MappingsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel_catalog.apps.mappings"
    label = "mappings"
    verbose_name = "Provider Mappings"
