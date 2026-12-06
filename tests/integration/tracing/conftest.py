from __future__ import annotations

import pytest


@pytest.fixture(scope="module")
def django_tracing_enabled() -> None:
    pytest.importorskip("opentelemetry.sdk")
    from iopp_django.tracing.settings import TracingSettings, configure_django_tracing

    configure_django_tracing(
        TracingSettings(enabled=True, service_name="iopp-django-integration-test"),
    )


@pytest.fixture
def otel_memory_exporter(django_tracing_enabled: None):  # noqa: ARG001
    from opentelemetry import trace
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = trace.get_tracer_provider()
    if hasattr(provider, "add_span_processor"):
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    yield exporter
    exporter.clear()