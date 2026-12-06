from __future__ import annotations

import pytest
from opentelemetry.trace import SpanKind

from iopp_django.context import bind_management_command_context
from iopp_django.tracing.spans import entrypoint_span


@pytest.mark.django_db
def test_management_command_entry_span(otel_memory_exporter: object) -> None:
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    assert isinstance(otel_memory_exporter, InMemorySpanExporter)

    with entrypoint_span(
        provider="acme",
        direction="pull",
        operation="bookmarks.sync",
        resource="contacts",
        run_id="run-span-1",
        enabled=True,
    ):
        with bind_management_command_context(
            provider="acme",
            direction="pull",
            operation="bookmarks.sync",
            resource="contacts",
            correlation_id="corr-cmd-span",
            run_id="run-span-1",
        ):
            pass

    finished = otel_memory_exporter.get_finished_spans()
    entry_spans = [span for span in finished if span.name == "iopp.entrypoint"]
    assert entry_spans, "expected entrypoint span from command wrapper"
    attrs = dict(entry_spans[-1].attributes or {})
    assert attrs.get("provider") == "acme"
    assert attrs.get("direction") == "pull"
    assert attrs.get("run_id") == "run-span-1"
    assert entry_spans[-1].kind in {SpanKind.INTERNAL, SpanKind.CLIENT}