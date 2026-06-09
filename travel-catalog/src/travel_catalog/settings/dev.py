"""Travel Catalog — dev settings.

Used by `uv run python manage.py runserver 0.0.0.0:8001` and the test suite.
"""

from __future__ import annotations

from .base import *  # noqa: F401,F403

DEBUG = True
ALLOWED_HOSTS = ["*"]

# In dev/test we tolerate the SQLite fallback if no DATABASE_URL is wired.
# Tests that need Postgres-specific features should mark themselves accordingly.
