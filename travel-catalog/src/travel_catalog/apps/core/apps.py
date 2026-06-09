"""Core app — health checks, structured logging, audit log model."""

from __future__ import annotations

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel_catalog.apps.core"
    label = "core"
    verbose_name = "Catalog Core"
