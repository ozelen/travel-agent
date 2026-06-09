from __future__ import annotations

from django.apps import AppConfig


class PricingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel_catalog.apps.pricing"
    label = "pricing"
    verbose_name = "Pricing"
