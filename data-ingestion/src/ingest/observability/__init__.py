"""Observability stubs per TA-010.

Structlog is configured for JSON output; OpenTelemetry SDK is initialised
with a no-op exporter so the codebase can be instrumented now and the
exporter swapped in when TA-010 lands.
"""

from __future__ import annotations

import logging
import sys

import structlog
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

from ingest.settings import get_settings

_configured = False


def configure_logging() -> None:
    """Idempotent structlog + OTel bootstrap."""

    global _configured
    if _configured:
        return
    settings = get_settings()

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=settings.log_level.upper(),
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, settings.log_level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )

    # No-op tracer provider — exporters are wired in TA-010.
    trace.set_tracer_provider(TracerProvider())

    _configured = True


def get_tracer(name: str) -> trace.Tracer:
    """Module-friendly tracer accessor."""

    return trace.get_tracer(name)
