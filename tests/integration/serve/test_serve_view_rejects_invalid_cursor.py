from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from django.test import RequestFactory
from iopp_http.serve import issue_serve_cursor
from tests.integration.serve.conftest import response_json

from iopp_django.serve import ServeViewSettings, create_django_serve_view
from iopp_django.serve.responses import encode_continuation_token


@pytest.mark.django_db
def test_serve_view_rejects_invalid_cursor(
    acme_serve_capability: object,
    acme_serve_manifest: object,
    acme_serve_scope: object,
) -> None:
    class Auth:
        def __call__(self, _request: object) -> None:
            return None

    class Reader:
        def __call__(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("read callback must not run for invalid cursor")

    view = create_django_serve_view(
        settings=ServeViewSettings(
            capability=acme_serve_capability,  # type: ignore[arg-type]
            auth_hook=Auth(),
            read_callback=Reader(),  # type: ignore[arg-type]
            manifest=acme_serve_manifest,  # type: ignore[arg-type]
        )
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    expired = issue_serve_cursor(
        scope=acme_serve_scope,  # type: ignore[arg-type]
        position_marker="001",
        issued_at=now - timedelta(hours=2),
        expires_at=now - timedelta(hours=1),
        rewind_allowed=False,
        terminal=False,
    )
    token = encode_continuation_token(expired)
    request = RequestFactory().get("/integrations/acme/events/", data={"cursor": token})

    response = view(request)

    assert response.status_code == 400
    body = response_json(response)
    assert body["status"] == "invalid_cursor"
    assert "records" not in body