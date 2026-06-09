"""Structlog wiring matching the TA-010 JSON envelope.

Every log line carries ``service``, ``service_version``, ``env``,
``timestamp``, plus whatever ``conversation_id`` / ``turn_id`` the
caller binds via ``contextvars``. Redaction is enforced by callers — no
raw user text appears in log payloads we control here.
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from agent_api.config import Settings


def configure_logging(settings: Settings) -> None:
    """Idempotent global logging configuration."""

    level = settings.log_level.upper()
    if level == "WARN":
        level = "WARNING"

    logging.basicConfig(
        stream=sys.stdout,
        level=level,
        format="%(message)s",
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="timestamp"),
            _envelope(settings),
            structlog.processors.dict_tracebacks,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level, logging.INFO)),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )


def _envelope(settings: Settings):  # type: ignore[no-untyped-def]
    """Inject the TA-010 common envelope keys."""

    def _processor(_logger, _name, event_dict):  # type: ignore[no-untyped-def]
        event_dict.setdefault("service", settings.service_name)
        event_dict.setdefault("service_version", settings.service_version)
        event_dict.setdefault("env", settings.env)
        return event_dict

    return _processor
