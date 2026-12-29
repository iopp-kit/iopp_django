from __future__ import annotations

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from iopp_http.lifecycle import Direction, Lifecycle, ProviderManifest


def response_json(response: HttpResponse) -> dict[str, object]:
    return json.loads(response.content.decode("utf-8"))


@pytest.fixture
def acme_receive_manifest() -> ProviderManifest:
    return ProviderManifest(
        provider_name="acme",
        lifecycle=Lifecycle.PERMANENT,
        directions=frozenset({Direction.RECEIVE}),
    )


def file_drop_multipart(
    *,
    drop_id: str = "drop-1",
    integrity_check: str = "trusted_path",
    manifest_ref: str | None = None,
    integrity_value: str | None = None,
    payload: bytes = b'{"rows":1}',
    filename: str = "batch.json",
) -> dict[str, object]:
    data: dict[str, object] = {
        "drop_id": drop_id,
        "integrity_check": integrity_check,
        "payload": SimpleUploadedFile(filename, payload, content_type="application/json"),
    }
    if manifest_ref is not None:
        data["manifest_ref"] = manifest_ref
    if integrity_value is not None:
        data["integrity_value"] = integrity_value
    return data