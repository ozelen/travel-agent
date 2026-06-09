"""IRIX Hotels HTTP client — OAuth2 + retry + 429-aware.

Mirrors the pattern proven on the data-ingestion side
(``data-ingestion/src/ingest/providers/irix/client.py``). The two clients
are intentionally separate processes — ingestion is a Celery worker with
long-lived state, this one lives inside the Django request path — but
they share the same retry shape, token-cache discipline, and
``Retry-After`` honouring policy.

Reads configuration from Django settings (``IRIX_HOTELS_*``) so the same
process can be reconfigured by env without touching code.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx
import structlog
from django.conf import settings
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from travel_catalog.integrations.irix.models_irix import IrixOAuthTokenResponse

log = structlog.get_logger(__name__)


class IrixAuthError(RuntimeError):
    """Raised when token acquisition fails irrecoverably (bad credentials)."""


class IrixTransientError(RuntimeError):
    """Wraps 5xx / 429 / network errors. Retried by tenacity."""


class IrixBadRequestError(RuntimeError):
    """4xx error other than 401/429 (caller passed invalid params)."""

    def __init__(self, status_code: int, body: str):
        super().__init__(f"IRIX returned {status_code}: {body[:200]}")
        self.status_code = status_code
        self.body = body


@dataclass(slots=True)
class _CachedToken:
    value: str
    expires_at: float  # epoch seconds


def _log_retry(retry_state: RetryCallState) -> None:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    log.warning(
        "irix.hotels.retry",
        attempt=retry_state.attempt_number,
        error=repr(exc) if exc else None,
    )


class IrixHotelsClient:
    """Thin httpx wrapper carrying an OAuth2 token cache for the Hotels API.

    Public methods:

    * :meth:`get_json` — GET an arbitrary path with optional query params.
    * :meth:`post_json` — POST a JSON body and return the parsed JSON.
    * :meth:`invalidate_token` — drop the cached token (used on 401).
    * :meth:`close` — release the underlying httpx connection pool.

    The retry policy is identical for both verbs: tenacity retries
    :class:`IrixTransientError` up to 5 attempts with exponential backoff
    (1s..30s). 4xx errors raise immediately (no retry) — they signal a
    caller bug, not provider flakiness.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        token_url: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        scopes: str | None = None,
        request_timeout_seconds: float | None = None,
        token_refresh_skew_seconds: int | None = None,
    ) -> None:
        self._base_url = base_url or settings.IRIX_HOTELS_BASE_URL
        self._token_url = token_url or settings.IRIX_HOTELS_TOKEN_URL
        self._client_id = client_id or settings.IRIX_HOTELS_CLIENT_ID
        self._client_secret = client_secret or settings.IRIX_HOTELS_CLIENT_SECRET
        self._scopes = scopes or settings.IRIX_HOTELS_SCOPES
        self._timeout = (
            request_timeout_seconds
            if request_timeout_seconds is not None
            else settings.IRIX_HOTELS_REQUEST_TIMEOUT_SECONDS
        )
        self._token_skew = (
            token_refresh_skew_seconds
            if token_refresh_skew_seconds is not None
            else settings.IRIX_HOTELS_TOKEN_REFRESH_SKEW_SECONDS
        )

        self._token: _CachedToken | None = None
        self._token_lock = threading.Lock()
        self._http = httpx.Client(
            base_url=self._base_url,
            timeout=self._timeout,
            headers={"Accept": "application/json"},
        )

    # ----- token plumbing -----------------------------------------------

    def get_token(self) -> str:
        """Return a cached token, refreshing once past the skew window."""

        now = time.time()
        cached = self._token
        if cached is not None and cached.expires_at - self._token_skew > now:
            return cached.value

        with self._token_lock:
            cached = self._token
            if (
                cached is not None
                and cached.expires_at - self._token_skew > time.time()
            ):
                return cached.value
            self._token = self._fetch_token()
            return self._token.value

    def _fetch_token(self) -> _CachedToken:
        log.info("irix.hotels.token.fetch", url=self._token_url)
        try:
            resp = httpx.post(
                self._token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "scope": self._scopes,
                },
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise IrixAuthError(f"IRIX token request failed: {exc}") from exc
        if resp.status_code >= 400:
            raise IrixAuthError(
                f"IRIX token request returned {resp.status_code}: {resp.text[:200]}"
            )
        payload = IrixOAuthTokenResponse.model_validate(resp.json())
        return _CachedToken(
            value=payload.access_token,
            expires_at=time.time() + payload.expires_in,
        )

    def invalidate_token(self) -> None:
        with self._token_lock:
            self._token = None

    # ----- HTTP verbs ----------------------------------------------------

    @retry(
        retry=retry_if_exception_type(IrixTransientError),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        before_sleep=_log_retry,
        reraise=True,
    )
    def get_json(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        extra_headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        return self._request("GET", path, params=params, json=None, extra_headers=extra_headers)

    @retry(
        retry=retry_if_exception_type(IrixTransientError),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        before_sleep=_log_retry,
        reraise=True,
    )
    def post_json(
        self,
        path: str,
        *,
        json: Mapping[str, Any],
        extra_headers: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        return self._request("POST", path, params=None, json=json, extra_headers=extra_headers)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None,
        json: Mapping[str, Any] | None,
        extra_headers: Mapping[str, str] | None,
    ) -> dict[str, Any]:
        token = self.get_token()
        headers: dict[str, str] = {"Authorization": f"Bearer {token}"}
        if json is not None:
            headers["Content-Type"] = "application/json"
        if extra_headers:
            headers.update(extra_headers)

        try:
            resp = self._http.request(
                method,
                path,
                params=dict(params) if params else None,
                json=dict(json) if json else None,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise IrixTransientError(f"network error: {exc}") from exc

        if resp.status_code == 401:
            self.invalidate_token()
            raise IrixTransientError("401 Unauthorized — token invalidated")
        if resp.status_code == 429:
            retry_after = resp.headers.get("Retry-After")
            try:
                if retry_after is not None:
                    time.sleep(min(float(retry_after), 30.0))
            except ValueError:
                pass
            raise IrixTransientError("429 rate-limited")
        if 500 <= resp.status_code < 600:
            raise IrixTransientError(f"{resp.status_code} server error")
        if 400 <= resp.status_code < 500:
            raise IrixBadRequestError(resp.status_code, resp.text)

        # Defensive: IRIX always returns JSON, but a misbehaving edge
        # might serve HTML — surface as transient (retry once) rather
        # than crashing the request thread.
        try:
            return resp.json()
        except ValueError as exc:
            raise IrixTransientError(f"malformed JSON body: {exc}") from exc

    def close(self) -> None:
        self._http.close()
