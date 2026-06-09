from __future__ import annotations

from django.apps import AppConfig


class HotelsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel_catalog.apps.hotels"
    label = "hotels"
    verbose_name = "Hotels"
