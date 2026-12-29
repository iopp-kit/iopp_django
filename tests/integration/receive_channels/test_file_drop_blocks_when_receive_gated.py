from __future__ import annotations

import pytest
from django.test import RequestFactory
from iopp_http.lifecycle import Direction, Lifecycle, ProviderManifest
from iopp_http.lifecycle.switches import LifecycleSwitchSnapshot
from tests.integration.receive_channels.conftest import file_drop_multipart, response_json
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter
from iopp_django.receive_channels import create_django_file_drop_receive_view


@pytest.mark.django_db
def test_file_drop_blocks_when_receive_not_declared() -> None:
    adapter = DjangoInboxAdapter(InboxRecordModel)
    manifest = ProviderManifest(
        provider_name="acme",
        lifecycle=Lifecycle.PERMANENT,
        directions=frozenset({Direction.PULL}),
    )

    class Authenticity:
        def verify(self, _request: object, _descriptor: object) -> None:
            return None

    class Storage:
        def store(self, *_args: object) -> str:
            raise AssertionError("storage must not run when gated")

    view = create_django_file_drop_receive_view(
        "acme",
        adapter,
        authenticity=Authenticity(),
        store_payload=Storage(),
        manifest=manifest,
        max_upload_bytes=1_000_000,
    )
    request = RequestFactory().post(
        "/file-drops/",
        data=file_drop_multipart(drop_id="gated-drop"),
        format="multipart",
    )

    response = view(request)

    assert response.status_code == 403
    body = response_json(response)
    assert body["status"] == "blocked"
    assert body["reason"] == "direction_blocked:not_declared"
    assert InboxRecordModel.objects.count() == 0


@pytest.mark.django_db
def test_file_drop_blocks_when_switch_disables_receive() -> None:
    adapter = DjangoInboxAdapter(InboxRecordModel)
    manifest = ProviderManifest(
        provider_name="acme",
        lifecycle=Lifecycle.PERMANENT,
        directions=frozenset({Direction.RECEIVE}),
    )
    switches = LifecycleSwitchSnapshot(disabled_directions=frozenset({Direction.RECEIVE}))

    class Authenticity:
        def verify(self, _request: object, _descriptor: object) -> None:
            return None

    class Storage:
        def store(self, *_args: object) -> str:
            raise AssertionError("storage must not run when gated")

    view = create_django_file_drop_receive_view(
        "acme",
        adapter,
        authenticity=Authenticity(),
        store_payload=Storage(),
        manifest=manifest,
        switches=switches,
        max_upload_bytes=1_000_000,
    )
    request = RequestFactory().post(
        "/file-drops/",
        data=file_drop_multipart(drop_id="switch-gated"),
        format="multipart",
    )

    response = view(request)

    assert response.status_code == 403
    assert response_json(response)["reason"] == "direction_blocked:direction_disabled"
    assert InboxRecordModel.objects.count() == 0