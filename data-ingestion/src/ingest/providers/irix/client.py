"""IRIX HTTP client.

* OAuth2 client-credentials with token caching (refresh before expiry).
* Token acquisition is guarded by a thread lock against the
  thundering-herd problem when many workers boot at once.
* Retries on transient 5xx + 429 via ``tenacity``; honours
  ``Retry-After`` from the server when present.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
import structlog
from tenacity import (
    RetryCallState,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ingest.providers.irix.models_irix import IrixOAuthTokenResponse
from ingest.settings import IrixSettings, get_irix_settings

log = structlog.get_logger(__name__)


class IrixAuthError(RuntimeError):
    """Raised when token acquisition fails irrecoverably."""


class IrixTransientError(RuntimeError):
    """Wraps 5xx / 429 / network errors — retried by tenacity."""


@dataclass(slots=True)
class _CachedToken:
    value: str
    expires_at: float  # epoch seconds


def _retry_on_transient(retry_state: RetryCallState) -> None:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    log.warning(
        "irix.retry",
        attempt=retry_state.attempt_number,
        error=repr(exc) if exc else None,
    )


class IrixClient:
    """Thin httpx wrapper carrying an OAuth2 token cache."""

    def __init__(self, settings: IrixSettings | None = None) -> None:
        self._settings = settings or get_irix_settings()
        self._token: _CachedToken | None = None
        self._token_lock = threading.Lock()
        self._http = httpx.Client(
            base_url=self._settings.base_url,
            timeout=self._settings.request_timeout_seconds,
            headers={"Accept": "application/hal+json, application/json"},
        )

    # ----- token plumbing ------------------------------------------------

    def get_token(self) -> str:
        """Return a cached token, refreshing it if past the skew window."""

        now = time.time()
        cached = self._token
        if (
            cached is not None
            and cached.expires_at - self._settings.token_refresh_skew_seconds > now
        ):
            return cached.value

        with self._token_lock:
            # Re-check under the lock to avoid duplicate refreshes.
            cached = self._token
            if (
                cached is not None
                and cached.expires_at - self._settings.token_refresh_skew_seconds > time.time()
            ):
                return cached.value
            self._token = self._fetch_token()
            return self._token.value

    def _fetch_token(self) -> _CachedToken:
        log.info("irix.token.fetch", url=self._settings.token_url)
        try:
            resp = httpx.post(
                self._settings.token_url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._settings.client_id,
                    "client_secret": self._settings.client_secret,
                    "scope": self._settings.scopes,
                },
                timeout=self._settings.request_timeout_seconds,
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

    # ----- HTTP ----------------------------------------------------------

    @retry(
        retry=retry_if_exception_type(IrixTransientError),
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        before_sleep=_retry_on_transient,
        reraise=True,
    )
    def get_json(self, path: str, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET a JSON endpoint. Retries on transient failures."""

        token = self.get_token()
        try:
            resp = self._http.get(
                path,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise IrixTransientError(f"network error: {exc}") from exc

        if resp.status_code == 401:
            # Token may have been invalidated server-side mid-cache.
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
        resp.raise_for_status()

        return resp.json()

    def close(self) -> None:
        self._http.close()
