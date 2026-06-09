"""Deterministic fake IRIX server.

Mirrors the real IRIX Mapping API surface closely enough that the
ingestion adapter's normalize layer is exercised end-to-end without real
credentials.

Endpoints served:

* ``POST /oauth/token`` — accepts any ``grant_type=client_credentials``
  body, returns a fake bearer + ``expires_in``.
* ``GET  /healthz`` — liveness probe.
* ``GET  /mapping/v1/<plural>`` — paginated HAL collection. Each one
  reads ``fixtures/<plural>.json`` (already shaped as a HAL envelope)
  and returns it verbatim.
* ``GET  /mapping/v1/languages`` — flat ``{"languages": [...]}`` shape
  (the real provider does not HAL-envelope this one).

Behaviour kept faithful to real IRIX:

* ``Authorization: Bearer ...`` is required on every Mapping call.
  Any non-empty bearer is accepted — credential enforcement tightens in
  a later ticket.
* Rate-limit response headers (``X-RateLimit-{Limit,Remaining,Reset}``)
  are present on every Mapping response so client retry tests can
  exercise the backoff branch.
* ``Accept: application/hal+json, application/json`` is the canonical
  request header (no enforcement — the adapter sends it).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

FIXTURES = Path(__file__).with_name("fixtures")

# Single shared rate-limit ceiling — purely cosmetic; the fake never
# actually rate-limits. Real IRIX uses a per-bucket ceiling under the
# "mapping-limiter" bucket name.
_RATE_LIMIT_CEILING = 1000

app = FastAPI(title="fake-irix", version="0.2.0")


def _rate_limit_headers() -> dict[str, str]:
    return {
        "X-RateLimit-Limit": str(_RATE_LIMIT_CEILING),
        "X-RateLimit-Remaining": str(_RATE_LIMIT_CEILING - 1),
        "X-RateLimit-Reset": str(int(time.time()) + 60),
    }


def _require_bearer(authorization: str | None) -> None:
    """Reject calls missing ``Authorization: Bearer ...`` with 401.

    Any non-empty bearer is accepted — tightening to real credential
    checking is deferred.
    """

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing or invalid bearer token")


def _load_fixture(name: str) -> dict:
    path = FIXTURES / f"{name}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"fixture {name!r} missing")
    return json.loads(path.read_text())


def _hal_response(name: str) -> JSONResponse:
    return JSONResponse(
        _load_fixture(name),
        headers={
            "Content-Type": "application/hal+json",
            **_rate_limit_headers(),
        },
    )


# --- OAuth ----------------------------------------------------------------


@app.post("/oauth/token")
async def token() -> JSONResponse:
    """Return a fake bearer for any ``client_credentials`` request.

    Body is intentionally not inspected — local-dev workflows do not
    need credential validation. Real IRIX expects
    ``grant_type=client_credentials&client_id=...&client_secret=...&scope=...``.
    Tightening this to validate the form body is deferred (see open
    questions in TA-014).
    """

    return JSONResponse(
        {
            "access_token": "fake-irix-token",
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": "read:mapping read:mapping-archive",
        }
    )


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


# --- Mapping API ----------------------------------------------------------


@app.get("/mapping/v1/countries")
async def countries(authorization: str | None = Header(default=None)) -> JSONResponse:
    _require_bearer(authorization)
    return _hal_response("countries")


@app.get("/mapping/v1/nationalities")
async def nationalities(authorization: str | None = Header(default=None)) -> JSONResponse:
    _require_bearer(authorization)
    return _hal_response("nationalities")


@app.get("/mapping/v1/cities")
async def cities(authorization: str | None = Header(default=None)) -> JSONResponse:
    _require_bearer(authorization)
    return _hal_response("cities")


@app.get("/mapping/v1/locations")
async def locations(authorization: str | None = Header(default=None)) -> JSONResponse:
    _require_bearer(authorization)
    return _hal_response("locations")


@app.get("/mapping/v1/regions")
async def regions(authorization: str | None = Header(default=None)) -> JSONResponse:
    _require_bearer(authorization)
    return _hal_response("regions")


@app.get("/mapping/v1/airlines")
async def airlines(authorization: str | None = Header(default=None)) -> JSONResponse:
    _require_bearer(authorization)
    return _hal_response("airlines")


@app.get("/mapping/v1/hotels")
async def hotels(authorization: str | None = Header(default=None)) -> JSONResponse:
    _require_bearer(authorization)
    return _hal_response("hotels")


@app.get("/mapping/v1/languages")
async def languages(authorization: str | None = Header(default=None)) -> JSONResponse:
    """Languages — flat ``{"languages": [...]}`` shape, not HAL."""

    _require_bearer(authorization)
    return JSONResponse(
        _load_fixture("languages"),
        headers={
            "Content-Type": "application/json",
            **_rate_limit_headers(),
        },
    )
