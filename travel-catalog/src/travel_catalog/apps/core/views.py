"""Health probes — Wave 2 convention.

  GET /healthz  -> 200 if the process is up. No external dependencies checked.
  GET /readyz   -> 200 if the default database is reachable.
"""

from __future__ import annotations

from django.db import connections
from django.db.utils import OperationalError
from django.http import HttpRequest, JsonResponse


def healthz(_request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok", "service": "travel-catalog"})


def readyz(_request: HttpRequest) -> JsonResponse:
    db_ok = True
    db_error: str | None = None
    try:
        conn = connections["default"]
        conn.ensure_connection()
    except OperationalError as exc:  # pragma: no cover - exercised in integration
        db_ok = False
        db_error = str(exc)

    body: dict[str, object] = {
        "status": "ok" if db_ok else "degraded",
        "service": "travel-catalog",
        "checks": {"database": "ok" if db_ok else "fail"},
    }
    if db_error:
        body["error"] = db_error
    return JsonResponse(body, status=200 if db_ok else 503)
