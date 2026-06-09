"""Shared task plumbing: retry policy + DLQ dispatch."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, TypeVar

import structlog
from celery import Task
from celery.exceptions import MaxRetriesExceededError

from ingest.dead_letter import handle_dead_letter
from ingest.providers import get_provider
from ingest.settings import get_settings

log = structlog.get_logger(__name__)

T = TypeVar("T")


def run_sync(
    task: Task,
    *,
    provider_name: str,
    concern: str,
    fetch: Callable[[Any], Iterable[T]],
    load: Callable[[Iterable[T]], int],
) -> dict[str, Any]:
    """Execute a sync: fetch from provider, then load.

    On transient failure the task retries with exponential backoff. When
    retries exhaust, the failure is sent to the DLQ handler.
    """

    settings = get_settings()
    adapter = get_provider(provider_name)
    log.info("ingest.task.start", provider=provider_name, concern=concern)
    try:
        adapter.authenticate()
        records = list(fetch(adapter))
        written = load(records)
        log.info(
            "ingest.task.ok",
            provider=provider_name,
            concern=concern,
            fetched=len(records),
            written=written,
        )
        return {"provider": provider_name, "concern": concern, "written": written}
    except Exception as exc:  # noqa: BLE001 — funnel into Celery retry / DLQ.
        log.warning(
            "ingest.task.error",
            provider=provider_name,
            concern=concern,
            error=str(exc),
            attempt=task.request.retries + 1,
        )
        try:
            raise task.retry(
                exc=exc,
                countdown=min(60 * (2**task.request.retries), 600),
                max_retries=settings.task_max_retries,
            )
        except MaxRetriesExceededError:
            handle_dead_letter.apply_async(
                kwargs={
                    "provider_name": provider_name,
                    "concern": concern,
                    "payload": {},
                    "error": repr(exc),
                },
            )
            raise
