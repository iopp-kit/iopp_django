from __future__ import annotations

import logging

import pytest
from django.test import RequestFactory
from tests.integration.receive_channels.conftest import file_drop_multipart, response_json
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.receive_channels import create_django_file_drop_receive_view


@pytest.mark.django_db
def test_file_drop_rejects_checksum_mismatch_without_inbox_row(
    acme_receive_manifest: object,
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter = DjangoInboxAdapter(InboxRecordModel)
    payload = b'{"rows":1}'

    class Authenticity:
        def verify(self, _request: object, _descriptor: object) -> None:
            return None

    class Storage:
        def store(self, *_args: object) -> str:
            raise AssertionError("storage must not run when integrity fails")

    view = create_django_file_drop_receive_view(
        "acme",
        adapter,
        authenticity=Authenticity(),
        store_payload=Storage(),
        manifest=acme_receive_manifest,
        max_upload_bytes=1_000_000,
    )
    request = RequestFactory().post(
        "/file-drops/",
        data=file_drop_multipart(
            drop_id="bad-checksum",
            integrity_check="checksum",
            integrity_value="sha256:expected",
            payload=payload,
        ),
        format="multipart",
    )

    with caplog.at_level(logging.DEBUG):
        response = view(request)

    assert response.status_code == 400
    body = response_json(response)
    assert body["error"] == "integrity_failure"
    assert body["reason"] == "checksum_mismatch"
    assert InboxRecordModel.objects.count() == 0
    assert payload.decode("ascii") not in caplog.text


@pytest.mark.django_db
def test_file_drop_rejects_missing_checksum_value(
    acme_receive_manifest: object,
) -> None:
    adapter = DjangoInboxAdapter(InboxRecordModel)

    class Authenticity:
        def verify(self, _request: object, _descriptor: object) -> None:
            return None

    class Storage:
        def store(self, *_args: object) -> str:
            raise AssertionError("storage must not run when integrity fails")

    view = create_django_file_drop_receive_view(
        "acme",
        adapter,
        authenticity=Authenticity(),
        store_payload=Storage(),
        manifest=acme_receive_manifest,
        max_upload_bytes=1_000_000,
    )
    request = RequestFactory().post(
        "/file-drops/",
        data=file_drop_multipart(
            drop_id="missing-checksum",
            integrity_check="checksum",
            integrity_value=None,
        ),
        format="multipart",
    )

    response = view(request)

    assert response.status_code == 400
    assert response_json(response)["reason"] == "missing_checksum_value"
    assert InboxRecordModel.objects.count() == 0