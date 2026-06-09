"""Travel Catalog — URL configuration.

Mounts:
  - /admin              built-in Django admin
  - /healthz, /readyz   liveness/readiness probes (Wave 2 convention)
  - /mcp/               MCP tool surface (HTTP+JSON dispatcher)
"""

from __future__ import annotations

from django.contrib import admin
from django.urls import include, path

from travel_catalog.apps.core import views as core_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz", core_views.healthz, name="healthz"),
    path("readyz", core_views.readyz, name="readyz"),
    path("mcp/", include("travel_catalog.apps.mcp_tools.urls")),
]
