"""Celery application entry point.

Tasks are auto-discovered under :mod:`ingest.tasks` and any provider
``tasks_*`` module under :mod:`ingest.providers`.
"""

from __future__ import annotations

from celery import Celery
from kombu import Exchange, Queue

from ingest.observability import configure_logging
from ingest.schedules import BEAT_SCHEDULE
from ingest.settings import get_settings

# Per-concern queue names mirror the loader concern names. They are
# enumerated once here so app.py + the queue topology stay in lock-step.
_CONCERN_QUEUES: tuple[str, ...] = (
    "countries",
    "nationalities",
    "languages",
    "cities",
    "locations",
    "regions",
    "airlines",
    "hotels",
)


def _build_queues() -> tuple[Queue, ...]:
    """Per-concern queues plus a shared DLQ.

    Naming matches the loader concerns to make routing trivial. The DLQ
    is consumed by :func:`ingest.dead_letter.handle_dead_letter`.
    """

    exchange = Exchange("ingest", type="direct", durable=True)
    dlq_exchange = Exchange("ingest.dlx", type="direct", durable=True)
    queue_args = {"x-dead-letter-exchange": "ingest.dlx"}
    queues: list[Queue] = [
        Queue(
            f"ingest.{concern}",
            exchange,
            routing_key=concern,
            queue_arguments=queue_args,
        )
        for concern in _CONCERN_QUEUES
    ]
    queues.append(Queue("ingest.dead_letter", dlq_exchange, routing_key="dead_letter"))
    return tuple(queues)


def _import_task_modules() -> None:
    """Force-import every module that defines a Celery task.

    Celery's ``include=[...]`` is lazy — workers import these on boot, but
    callers that build the app via :func:`create_app` (tests, the
    ``inspect registered`` CLI) need eager registration.
    """

    import ingest.dead_letter  # noqa: F401
    import ingest.providers.irix.tasks_irix  # noqa: F401
    import ingest.tasks.sync_airlines  # noqa: F401
    import ingest.tasks.sync_cities  # noqa: F401
    import ingest.tasks.sync_countries  # noqa: F401
    import ingest.tasks.sync_hotels  # noqa: F401
    import ingest.tasks.sync_languages  # noqa: F401
    import ingest.tasks.sync_locations  # noqa: F401
    import ingest.tasks.sync_nationalities  # noqa: F401
    import ingest.tasks.sync_regions  # noqa: F401


def create_app() -> Celery:
    """Build the Celery application from environment-loaded settings."""

    configure_logging()
    settings = get_settings()

    app = Celery(
        "ingest",
        broker=settings.broker_url,
        backend=settings.result_backend,
        include=[
            "ingest.tasks.sync_airlines",
            "ingest.tasks.sync_cities",
            "ingest.tasks.sync_countries",
            "ingest.tasks.sync_hotels",
            "ingest.tasks.sync_languages",
            "ingest.tasks.sync_locations",
            "ingest.tasks.sync_nationalities",
            "ingest.tasks.sync_regions",
            "ingest.providers.irix.tasks_irix",
            "ingest.dead_letter",
        ],
    )

    task_routes: dict[str, dict[str, str]] = {
        f"ingest.tasks.sync_{concern}.*": {"queue": f"ingest.{concern}"}
        for concern in _CONCERN_QUEUES
    }
    task_routes["ingest.providers.irix.tasks_irix.*"] = {"queue": "ingest.hotels"}
    task_routes["ingest.dead_letter.*"] = {"queue": "ingest.dead_letter"}

    app.conf.update(
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_default_queue="ingest.countries",
        task_default_exchange="ingest",
        task_default_routing_key="countries",
        task_queues=_build_queues(),
        task_routes=task_routes,
        task_default_retry_delay=settings.task_default_retry_delay_seconds,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        beat_schedule=BEAT_SCHEDULE,
    )

    _import_task_modules()
    return app


# Module-level Celery instance — Celery CLI imports ``ingest.app:app``.
app = create_app()
