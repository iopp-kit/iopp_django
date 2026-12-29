from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
from django.test import RequestFactory
from iopp_http.observability.context import get_operation_context
from iopp_http.receive import HmacSignatureVerifier
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.commands import run_management_command
from iopp_django.receive import create_django_receive_view


def _sign_webhook(secret: str, body: bytes, timestamp: str) -> str:
    payload = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), payload, sha256).hexdigest()


@pytest.mark.django_db
def test_django_entrypoints_reuse_operation_context_with_receive_view_keeps_correlation_id() -> None:  # noqa: E501
    dispatcher_context_ids: list[str | None] = []
    adapter = DjangoInboxAdapter(
        InboxRecordModel,
        dispatcher=lambda row_id: dispatcher_context_ids.append(
            get_operation_context().correlation_id if get_operation_context() is not None else None
        ),
    )
    view = create_django_receive_view(
        "acme",
        HmacSignatureVerifier("secret", max_age=timedelta(minutes=5)),
        adapter,
        resource="contacts",
    )
    body = b'{"event":"created"}'
    timestamp = str(int(datetime.now(tz=UTC).timestamp()))
    request = RequestFactory().post(
        "/webhooks/acme/",
        data=body,
        content_type="application/json",
        HTTP_X_TIMESTAMP=timestamp,
        HTTP_X_SIGNATURE=_sign_webhook("secret", body, timestamp),
        HTTP_X_DELIVERY_ID="delivery-1",
        HTTP_X_CORRELATION_ID="corr-123",
    )

    response = view(request)

    assert response.status_code == 202
    assert dispatcher_context_ids == ["corr-123"]
    row = InboxRecordModel.objects.get(delivery_id="delivery-1")
    assert row.correlation_id == "corr-123"


@pytest.mark.django_db
def test_django_entrypoints_reuse_operation_context_with_management_command_binds_scope() -> None:
    seen_contexts: list[tuple[str, str, str | None]] = []

    def callback() -> int:
        current = get_operation_context()
        assert current is not None
        seen_contexts.append((current.provider, current.correlation_id, current.run_id))
        return 7

    result = run_management_command(
        provider="acme",
        direction="pull",
        operation="bookmarks.sync",
        callback=callback,
        resource="contacts",
        correlation_id="corr-cmd-1",
        run_id="run-1",
    )

    assert result == 7
    assert seen_contexts == [("acme", "corr-cmd-1", "run-1")]
