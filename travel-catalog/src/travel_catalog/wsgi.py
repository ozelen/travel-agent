"""WSGI entrypoint for Travel Catalog."""

from __future__ import annotations

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "travel_catalog.settings.prod")

application = get_wsgi_application()
