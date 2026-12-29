from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
from django.test import RequestFactory
from iopp_http.observability.tracing import current_trace_id
from iopp_http.receive import HmacSignatureVerifier
from tests.testapp.models import InboxRecordModel

import iopp_django  # noqa: F401 — import must not require OTEL extras
from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.receive import create_django_receive_view
from iopp_django.tracing.middleware import DjangoTracingMiddleware
from iopp_django.tracing.settings import TracingSettings, configure_django_tracing


def _sign_webhook(secret: str, body: bytes, timestamp: str) -> str:
    payload = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), payload, sha256).hexdigest()


@pytest.fixture(autouse=True)
def _tracing_off() -> None:
    configure_django_tracing(TracingSettings(enabled=False, service_name="unused"))


@pytest.mark.django_db
def test_tracing_disabled_is_noop_with_receive_view_unchanged() -> None:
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
        HTTP_X_DELIVERY_ID="delivery-tracing-off",
    )

    response = wrapped(request)

    assert response.status_code == 202
    assert trace_ids == [None]
    assert InboxRecordModel.objects.filter(delivery_id="delivery-tracing-off").exists()