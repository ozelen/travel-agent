"""Travel Catalog — base Django settings.

Wave 2 convention: env prefix CATALOG_*.
This module is environment-agnostic; dev.py and prod.py override pieces of it.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent.parent.parent.parent

# --- Core security --------------------------------------------------------
SECRET_KEY = os.environ.get("CATALOG_SECRET_KEY", "dev-only-not-real")
DEBUG = os.environ.get("CATALOG_DEBUG", "0") == "1"
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get(
        "CATALOG_ALLOWED_HOSTS", "localhost,travel-catalog"
    ).split(",")
    if h.strip()
]

# --- Apps -----------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Travel Catalog apps. Each owns its slice of the catalog_db schema.
    "travel_catalog.apps.core",
    "travel_catalog.apps.destinations",
    "travel_catalog.apps.hotels",
    "travel_catalog.apps.mappings",
    "travel_catalog.apps.pricing",
    "travel_catalog.apps.mcp_tools",
    # TA-004: ingestion-write reference tables (see data-ingestion loader).
    "travel_catalog.apps.reference_data",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "travel_catalog.urls"
WSGI_APPLICATION = "travel_catalog.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


# --- Database -------------------------------------------------------------
def _parse_db_url(url: str) -> dict[str, object]:
    """Minimal postgresql:// URL parser. We avoid an extra dep (dj-database-url).

    Falls back to SQLite when CATALOG_DATABASE_URL is unset so contributors can
    run `manage.py check` without provisioning Postgres.
    """
    if not url:
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": str(BASE_DIR / "db.sqlite3"),
        }
    parsed = urlparse(url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": parsed.path.lstrip("/") or "catalog_db",
        "USER": parsed.username or "",
        "PASSWORD": parsed.password or "",
        "HOST": parsed.hostname or "",
        "PORT": str(parsed.port or ""),
    }


DATABASES = {"default": _parse_db_url(os.environ.get("CATALOG_DATABASE_URL", ""))}

# --- Cache (Redis) --------------------------------------------------------
# Used for the catalog search cache and (later) rate-limit counters.
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": os.environ.get(
            "CATALOG_REDIS_URL", "redis://redis:6379/1"
        ),
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
        },
    }
}

# --- I18N / static --------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Service identity / observability -------------------------------------
SERVICE_NAME = os.environ.get("CATALOG_SERVICE_NAME", "travel-catalog")
LOG_LEVEL = os.environ.get("CATALOG_LOG_LEVEL", "INFO")

# --- MCP tool surface -----------------------------------------------------
# Defaults; per-tool config may override (TA-007 will formalize).
MCP_DEFAULT_TIMEOUT_MS = int(os.environ.get("CATALOG_MCP_DEFAULT_TIMEOUT_MS", "5000"))
MCP_DEFAULT_RPM = int(os.environ.get("CATALOG_MCP_DEFAULT_RPM", "60"))
# Authz backend selector. dev = AlwaysAllow, deny=DenyAll (tests).
# Real token/session backends arrive in TA-011.
AUTHZ_BACKEND = os.environ.get("CATALOG_AUTHZ_BACKEND", "dev")

# --- IRIX Hotels integration (TA-006, track B) ----------------------------
# Production wiring lives in prod.py; values here are dev defaults that
# keep `manage.py check` working without a real IRIX tenant. The factory
# in travel_catalog.integrations resolves CATALOG_HOTELS_SEARCH_CLIENT to
# an importable dotted path; tests swap in the in-memory stub.
IRIX_HOTELS_BASE_URL = os.environ.get(
    "IRIX_BASE_URL", "https://reseller.travelzone.app/reseller/api"
)
IRIX_HOTELS_TOKEN_URL = os.environ.get(
    "IRIX_TOKEN_URL", "https://reseller.travelzone.app/reseller/oauth/token"
)
IRIX_HOTELS_CLIENT_ID = os.environ.get("IRIX_CLIENT_ID", "")
IRIX_HOTELS_CLIENT_SECRET = os.environ.get("IRIX_CLIENT_SECRET", "")
IRIX_HOTELS_SCOPES = os.environ.get("IRIX_SCOPES_HOTELS", "read:hotels-search")
IRIX_HOTELS_REQUEST_TIMEOUT_SECONDS = float(
    os.environ.get("IRIX_HOTELS_REQUEST_TIMEOUT_SECONDS", "30")
)
IRIX_HOTELS_TOKEN_REFRESH_SKEW_SECONDS = int(
    os.environ.get("IRIX_HOTELS_TOKEN_REFRESH_SKEW_SECONDS", "60")
)

# Provider-neutral seam: the MCP tools layer calls into whatever class
# this dotted path points to. Override in tests to inject the in-memory
# stub; production points to the IRIX implementation.
CATALOG_HOTELS_SEARCH_CLIENT = os.environ.get(
    "CATALOG_HOTELS_SEARCH_CLIENT",
    "travel_catalog.integrations.irix.IrixHotelsSearchClient",
)
