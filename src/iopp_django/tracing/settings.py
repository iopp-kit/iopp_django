from __future__ import annotations

from dataclasses import dataclass

_CONFIGURED = False
_TRACING_ENABLED = False


@dataclass(frozen=True, slots=True)
class TracingSettings:
    enabled: bool
    service_name: str
    propagate_w3c: bool = True


def is_tracing_enabled() -> bool:
    return _TRACING_ENABLED


def configure_django_tracing(settings: TracingSettings) -> None:
    """Register OTEL for Django when enabled; no-op when disabled."""
    global _CONFIGURED, _TRACING_ENABLED
    _TRACING_ENABLED = settings.enabled
    if not settings.enabled:
        return
    if _CONFIGURED:
        return
    try:
        from opentelemetry import trace
        from opentelemetry.instrumentation.django import DjangoInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
    except ImportError as exc:
        raise ImportError(
            "Django tracing requires optional OTEL packages. "
            'Install with: pip install "iopp-django[tracing]"'
        ) from exc
    resource = Resource.create({"service.name": settings.service_name})
    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)
    DjangoInstrumentor().instrument()
    _CONFIGURED = True


def reset_django_tracing_state() -> None:
    """Test helper: clear configure flags so a fresh provider can be registered."""
    global _CONFIGURED, _TRACING_ENABLED
    _CONFIGURED = False
    _TRACING_ENABLED = False