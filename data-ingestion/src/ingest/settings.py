"""Runtime configuration loaded from ``INGEST_*`` and ``IRIX_*`` env vars.

Two settings models keep concerns isolated:

* :class:`IngestSettings` — Celery + DB + observability for the service.
* :class:`IrixSettings` — credentials and endpoints for the IRIX adapter.
  Empty defaults; real values come from the environment only.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class IngestSettings(BaseSettings):
    """Service-wide settings. Prefix: ``INGEST_``."""

    model_config = SettingsConfigDict(env_prefix="INGEST_", extra="ignore")

    broker_url: str = "amqp://app:app@rabbitmq:5672//"
    result_backend: str = "redis://redis:6379/2"
    catalog_database_url: str = "postgresql+psycopg://app:app@postgres:5432/catalog_db"

    log_level: str = "INFO"
    environment: str = "local"

    # Default freshness window when a provider does not give one.
    default_freshness_ttl_seconds: int = 86_400

    # Where ingest failures land. See docs/failure-modes.md.
    failures_table: str = "ingest_failures"

    # Celery task default — broad enough that adapters can override per-task.
    task_default_retry_delay_seconds: int = 30
    task_max_retries: int = 5


class IrixSettings(BaseSettings):
    """IRIX adapter settings. Prefix: ``IRIX_``.

    Empty credential defaults are intentional — the local-dev fake server
    accepts any client, and real credentials must come from the runtime env.
    """

    model_config = SettingsConfigDict(env_prefix="IRIX_", extra="ignore")

    base_url: str = "http://fake-irix:9090"
    token_url: str = "http://fake-irix:9090/oauth/token"
    client_id: str = ""
    client_secret: str = ""
    # Real-IRIX least-privilege ingestion scope set (see
    # data-ingestion/docs/providers/irix.md). ``read:mapping`` covers the
    # paginated collections; ``read:mapping-archive`` is for the bulk
    # full-snapshot endpoint reserved for a future ticket.
    scopes: str = "read:mapping read:mapping-archive"
    request_timeout_seconds: float = 15.0
    max_retries: int = 5

    # How many seconds before token expiry we refresh.
    token_refresh_skew_seconds: int = Field(default=30, ge=0)


@lru_cache(maxsize=1)
def get_settings() -> IngestSettings:
    return IngestSettings()


@lru_cache(maxsize=1)
def get_irix_settings() -> IrixSettings:
    return IrixSettings()
