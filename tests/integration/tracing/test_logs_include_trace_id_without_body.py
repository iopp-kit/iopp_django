from __future__ import annotations

import hmac
import io
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
import structlog
from django.test import RequestFactory
from iopp_http.observability.logging import assert_log_redaction, configure_integration_logging
from iopp_http.receive import HmacSignatureVerifier
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.receive import create_django_receive_view
from iopp_django.tracing.middleware import DjangoTracingMiddleware


def _sign_webhook(secret: str, body: bytes, timestamp: str) -> str:
    payload = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), payload, sha256).hexdigest()


@pytest.mark.django_db
def test_logs_include_trace_id_without_body(otel_memory_exporter: object) -> None:  # noqa: ARG001
    configure_integration_logging()
    buffer = io.StringIO()
    structlog.configure(
        processors=[
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=buffer),
    )
    log = structlog.get_logger("iopp_django.tracing.test")
    logged_lines: list[str] = []

    def dispatcher(_row_id: str) -> None:
        from iopp_http.observability.logging import (
            _apply_redaction,
            _merge_operation_context,
            _merge_trace_id,
        )

        event = _merge_operation_context(log, "info", {"event": "intake", "inbox_id": "inbox-1"})
        event = _merge_trace_id(log, "info", event)
        event = _apply_redaction(log, "info", event)
        logged_lines.append(json.dumps(event))

    adapter = DjangoInboxAdapter(InboxRecordModel, dispatcher=dispatcher)
    view = create_django_receive_view(
        "acme",
        HmacSignatureVerifier("secret", max_age=timedelta(minutes=5)),
        adapter,
        resource="contacts",
    )
    wrapped = DjangoTracingMiddleware(view)
    body = b'{"event":"created","secret_token":"must-not-appear"}'
    timestamp = str(int(datetime.now(tz=UTC).timestamp()))
    request = RequestFactory().post(
        "/webhooks/acme/",
        data=body,
        content_type="application/json",
        HTTP_X_TIMESTAMP=timestamp,
        HTTP_X_SIGNATURE=_sign_webhook("secret", body, timestamp),
        HTTP_X_DELIVERY_ID="delivery-log-trace",
    )

    response = wrapped(request)

    assert response.status_code == 202
    assert logged_lines
    payload = json.loads(logged_lines[0])
    assert payload.get("trace_id")
    assert "body" not in payload
    assert_log_redaction(logged_lines, ["secret_token", body.decode("utf-8")])