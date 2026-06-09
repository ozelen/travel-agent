"""Runtime configuration for Agent API.

All settings are loaded from environment variables prefixed with
``AGENT_API_``. Defaults are dev-safe — production deployments override
them via the platform's secret/config mechanism.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Process-wide settings.

    Settings are immutable for the lifetime of the process. Call
    :func:`get_settings` (lru-cached) rather than instantiating directly.
    """

    model_config = SettingsConfigDict(
        env_prefix="AGENT_API_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Service identity --------------------------------------------------
    env: Literal["local", "dev", "staging", "prod"] = "local"
    service_name: str = "agent-api"
    service_version: str = "0.1.0"
    log_level: Literal["DEBUG", "INFO", "WARN", "WARNING", "ERROR"] = "INFO"

    # --- Networking --------------------------------------------------------
    host: str = "0.0.0.0"
    port: int = 8000

    # --- Datastores --------------------------------------------------------
    database_url: str = "postgresql+psycopg://app:app@localhost:5432/agent_db"
    redis_url: str = "redis://localhost:6379/0"

    # --- LLM provider ------------------------------------------------------
    llm_provider: Literal["mock", "openai", "anthropic"] = "mock"
    llm_model: str = "mock-model"
    llm_api_key: str = ""

    # --- Budgets -----------------------------------------------------------
    token_budget_per_conversation: int = Field(default=200_000, ge=0)
    token_budget_per_turn: int = Field(default=8_000, ge=0)
    rolling_summary_trigger_tokens: int = Field(default=8_000, ge=0)


class CatalogMcpSettings(BaseSettings):
    """Travel Catalog MCP client settings.

    Lives under its own prefix so the Catalog service can reuse the env
    surface without colliding with ``AGENT_API_*``.

    ``service_token`` is kept for backward compat with the existing
    ``CATALOG_MCP_SERVICE_TOKEN`` env. The S-003 contract names the
    auth token ``AGENT_API_CATALOG_AUTH_TOKEN`` — we read both via the
    explicit env alias on :attr:`auth_token`. Either value is fine in
    dev; the HTTP client prefers ``auth_token`` when both are set.
    """

    model_config = SettingsConfigDict(
        env_prefix="CATALOG_MCP_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    url: str = "http://localhost:8001/mcp"
    # The live IRIX search/start handshake plus the wait_for_ready poll loop
    # can take 15-30s — and the per-tool timeout_seconds parameter caps at 60s
    # (see SearchDestinationLiveInput / FindFlightsLiveInput). 65s gives a
    # small buffer for the catalog-side overhead.
    timeout_seconds: float = 65.0
    service_token: str = "dev-service-token"
    transport: Literal["mock", "http"] = "mock"
    # Explicit env name per S-003 contract. Empty string ⇒ "no Authorization
    # header" — acceptable in dev. ``AliasChoices`` lets the field accept the
    # canonical env (``AGENT_API_CATALOG_AUTH_TOKEN``), the prefix-stripped
    # init kwarg (``auth_token``), or the prefixed env
    # (``CATALOG_MCP_AUTH_TOKEN``).
    auth_token: str = Field(
        default="",
        validation_alias=AliasChoices(
            "AGENT_API_CATALOG_AUTH_TOKEN",
            "CATALOG_MCP_AUTH_TOKEN",
            "auth_token",
        ),
    )
    principal_id: str = "agent-api"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings accessor — safe for FastAPI ``Depends``."""

    return Settings()


@lru_cache(maxsize=1)
def get_catalog_mcp_settings() -> CatalogMcpSettings:
    """Cached Catalog MCP settings accessor."""

    return CatalogMcpSettings()
