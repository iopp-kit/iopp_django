from __future__ import annotations

import pytest
from django.test import RequestFactory
from iopp_http.lifecycle import Direction, Lifecycle, ProviderManifest
from tests.integration.serve.conftest import response_json

from iopp_django.serve import ServeViewSettings, create_django_serve_view


@pytest.mark.django_db
def test_serve_view_blocks_when_direction_gated(
    acme_serve_capability: object,
) -> None:
    manifest = ProviderManifest(
        provider_name="acme",
        lifecycle=Lifecycle.PERMANENT,
        directions=frozenset({Direction.PULL}),
    )

    class Auth:
        def __call__(self, _request: object) -> None:
            return None

    class Reader:
        def __call__(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("read callback must not run when direction is gated")

    view = create_django_serve_view(
        settings=ServeViewSettings(
            capability=acme_serve_capability,  # type: ignore[arg-type]
            auth_hook=Auth(),
            read_callback=Reader(),  # type: ignore[arg-type]
            manifest=manifest,
        )
    )
    request = RequestFactory().get("/integrations/acme/events/")

    response = view(request)

    assert response.status_code == 403
    body = response_json(response)
    assert body["status"] == "blocked_direction"
    assert body["block_reason"] == "direction_blocked:not_declared"