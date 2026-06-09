"""Travel Catalog — prod-shape settings.

This is the settings module the Docker image targets. It locks down a few
knobs but defers real hardening (HSTS, secure cookies, etc.) to TA-011 +
infrastructure work in TA-009/TA-012.
"""

from __future__ import annotations

import os

from .base import *  # noqa: F401,F403

DEBUG = False

# Required in prod-shape; fail loudly if unset.
_secret = os.environ.get("CATALOG_SECRET_KEY")
if not _secret or _secret == "dev-only-not-real":  # noqa: S105  pragma: no cover
    raise RuntimeError(
        "CATALOG_SECRET_KEY must be set to a real value in prod settings."
    )
SECRET_KEY = _secret

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
