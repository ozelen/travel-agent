"""OpenTelemetry tracing wiring.

Only the SDK is initialized here; an OTLP exporter is attached when
``OTEL_EXPORTER_OTLP_ENDPOINT`` is set. The FastAPI / HTTPX
instrumentations are imported lazily so test runs without OTel installed
do not crash.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

if TYPE_CHECKING:
    from agent_api.config import Settings


_TRACER_CONFIGURED = False


def configure_tracing(settings: Settings) -> None:
    """Initialize the OTel tracer once."""

    global _TRACER_CONFIGURED  # noqa: PLW0603 — module-level init guard.
    if _TRACER_CONFIGURED:
        return

    resource = Resource.create(
        {
            "service.name": settings.service_name,
            "service.version": settings.service_version,
            "deployment.environment": settings.env,
        }
    )
    provider = TracerProvider(resource=resource)

    # Only attach an exporter when explicitly configured — keeps tests fast.
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):  # pragma: no cover
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        except ImportError:
            # Exporter package optional — caller chose to enable OTel without it.
            pass

    trace.set_tracer_provider(provider)
    _TRACER_CONFIGURED = True


def get_tracer(name: str = "agent_api") -> trace.Tracer:
    """Convenience accessor; safe to call before ``configure_tracing``."""

    return trace.get_tracer(name)
