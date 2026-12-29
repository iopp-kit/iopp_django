from __future__ import annotations

import pytest
from django.test import RequestFactory
from iopp_http.observability.context import get_operation_context
from tests.integration.receive_channels.conftest import file_drop_multipart, response_json
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.receive_channels import create_django_file_drop_receive_view


@pytest.mark.django_db
def test_file_drop_upload_enqueues_inbox_row(
    acme_receive_manifest: object,
) -> None:
    dispatched: list[str] = []
    context_mechanisms: list[str | None] = []

    def dispatcher(row_id: str) -> None:
        dispatched.append(row_id)
        current = get_operation_context()
        context_mechanisms.append(
            current.related_ids.get("mechanism") if current is not None else None
        )

    adapter = DjangoInboxAdapter(InboxRecordModel, dispatcher=dispatcher)

    class Authenticity:
        def verify(self, _request: object, _descriptor: object) -> None:
            return None

    class Storage:
        def store(self, _request: object, descriptor: object, _payload: object) -> str:
            return f"storage://drops/{descriptor.drop_id}"

    view = create_django_file_drop_receive_view(
        "acme",
        adapter,
        authenticity=Authenticity(),
        store_payload=Storage(),
        manifest=acme_receive_manifest,
        max_upload_bytes=1_000_000,
    )
    request = RequestFactory().post(
        "/integrations/acme/file-drops/",
        data=file_drop_multipart(drop_id="batch-upload"),
        format="multipart",
        HTTP_X_CORRELATION_ID="corr-upload-1",
    )

    response = view(request)

    assert response.status_code == 202
    payload = response_json(response)
    assert payload["status"] == "accepted"
    assert payload["delivery_id"] == "acme:file_drop:batch-upload:no-manifest"
    row = InboxRecordModel.objects.get(delivery_id=payload["delivery_id"])
    assert row.provider == "acme"
    assert row.resource == "file_drop"
    assert row.correlation_id == "corr-upload-1"
    assert dispatched == [str(row.pk)]
    assert context_mechanisms == ["file_drop"]