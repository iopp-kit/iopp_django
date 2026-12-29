from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
from django.test import RequestFactory
from iopp_http.observability.tracing import current_trace_id
from iopp_http.receive import HmacSignatureVerifier
from opentelemetry.trace import SpanKind
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.receive import create_django_receive_view
from iopp_django.tracing.middleware import DjangoTracingMiddleware


def _sign_webhook(secret: str, body: bytes, timestamp: str) -> str:
    payload = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), payload, sha256).hexdigest()


@pytest.mark.django_db
def test_receive_view_has_server_span_when_enabled(
    otel_memory_exporter: object,
) -> None:
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    assert isinstance(otel_memory_exporter, InMemorySpanExporter)
    trace_ids: list[str | None] = []
    adapter = DjangoInboxAdapter(
        InboxRecordModel,
        dispatcher=lambda _row_id: trace_ids.append(current_trace_id()),
    )
    view = create_django_receive_view(
        "acme",
        HmacSignatureVerifier("secret", max_age=timedelta(minutes=5)),
        adapter,
        resource="contacts",
    )
    wrapped = DjangoTracingMiddleware(view)
    body = b'{"event":"created"}'
    timestamp = str(int(datetime.now(tz=UTC).timestamp()))
    request = RequestFactory().post(
        "/webhooks/acme/",
        data=body,
        content_type="application/json",
        HTTP_X_TIMESTAMP=timestamp,
        HTTP_X_SIGNATURE=_sign_webhook("secret", body, timestamp),
        HTTP_X_DELIVERY_ID="delivery-tracing-on",
    )

    response = wrapped(request)

    assert response.status_code == 202
    assert trace_ids[0] is not None
    finished = otel_memory_exporter.get_finished_spans()
    server_spans = [span for span in finished if span.kind == SpanKind.SERVER]
    assert server_spans, "expected at least one HTTP server span"