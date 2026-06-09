"""Dead-letter queue handler.

Failures that exhaust retries route here. The handler writes one row per
failed delivery into ``ingest_failures`` so operators can replay or analyse.
Where the table lives is open question Q4 in the README.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog
from celery import shared_task
from sqlalchemy import text

from ingest.loaders.db import get_engine
from ingest.settings import get_settings

log = structlog.get_logger(__name__)


@shared_task(
    name="ingest.dead_letter.handle_dead_letter",
    bind=True,
    acks_late=True,
    queue="ingest.dead_letter",
)
def handle_dead_letter(  # type: ignore[no-untyped-def]
    self,
    *,
    provider_name: str,
    concern: str,
    payload: dict[str, Any],
    error: str,
    occurred_at: str | None = None,
) -> None:
    """Persist a failed ingestion attempt for later inspection / replay.

    Schema (managed by Travel Catalog migrations — see TA-004)::

        ingest_failures (
            id           bigserial PRIMARY KEY,
            provider     text NOT NULL,
            concern      text NOT NULL,    -- destinations | hotels | ...
            payload      jsonb NOT NULL,
            error        text NOT NULL,
            occurred_at  timestamptz NOT NULL DEFAULT now()
        )
    """

    settings = get_settings()
    timestamp = occurred_at or datetime.now(tz=UTC).isoformat()
    log.error(
        "ingest.dead_letter",
        provider=provider_name,
        concern=concern,
        error=error,
    )

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
                INSERT INTO {settings.failures_table}
                    (provider, concern, payload, error, occurred_at)
                VALUES
                    (:provider, :concern, CAST(:payload AS jsonb), :error, :occurred_at)
                """  # noqa: S608 — table name comes from settings, not user input.
            ),
            {
                "provider": provider_name,
                "concern": concern,
                "payload": payload,
                "error": error,
                "occurred_at": timestamp,
            },
        )
