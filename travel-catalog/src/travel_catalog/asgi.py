"""ASGI entrypoint for Travel Catalog (reserved for future SSE/streaming use)."""

from __future__ import annotations

import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "travel_catalog.settings.prod")

application = get_asgi_application()
