from __future__ import annotations

import pytest
from django.test import RequestFactory
from tests.integration.receive_channels.conftest import file_drop_multipart
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.receive_channels import create_django_file_drop_receive_view


@pytest.mark.django_db
def test_file_drop_dedupes_delivery_id(acme_receive_manifest: object) -> None:
    dispatched: list[str] = []
    adapter = DjangoInboxAdapter(
        InboxRecordModel,
        dispatcher=lambda row_id: dispatched.append(row_id),
    )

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
    factory = RequestFactory()
    kwargs = {
        "data": file_drop_multipart(drop_id="dedupe-drop"),
        "format": "multipart",
    }

    first = view(factory.post("/file-drops/", **kwargs))
    second = view(factory.post("/file-drops/", **kwargs))

    assert first.status_code == 202
    assert second.status_code == 202
    delivery_id = "acme:file_drop:dedupe-drop:no-manifest"
    assert InboxRecordModel.objects.filter(delivery_id=delivery_id).count() == 1
    assert len(dispatched) == 1