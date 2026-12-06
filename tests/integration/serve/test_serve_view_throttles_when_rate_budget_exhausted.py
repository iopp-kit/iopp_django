from __future__ import annotations

import pytest
from django.test import RequestFactory
from tests.integration.serve.conftest import response_json

from iopp_django.serve import ServeViewSettings, create_django_serve_view


@pytest.mark.django_db
def test_serve_view_throttles_when_rate_budget_exhausted(
    acme_serve_capability: object,
    acme_serve_manifest: object,
) -> None:
    class Auth:
        def __call__(self, _request: object) -> None:
            return None

    class Reader:
        def __call__(self, *_args: object, **_kwargs: object) -> object:
            raise AssertionError("read callback must not run when throttled")

    class RateBudget:
        def __call__(self, _request: object, *, capability: object) -> bool:
            del capability
            return True

    view = create_django_serve_view(
        settings=ServeViewSettings(
            capability=acme_serve_capability,  # type: ignore[arg-type]
            auth_hook=Auth(),
            read_callback=Reader(),  # type: ignore[arg-type]
            manifest=acme_serve_manifest,  # type: ignore[arg-type]
            rate_budget_hook=RateBudget(),
        )
    )
    request = RequestFactory().get("/integrations/acme/events/")

    response = view(request)

    assert response.status_code == 429
    assert response["Retry-After"] == "60"
    body = response_json(response)
    assert body["status"] == "throttled"
    assert body["block_reason"] == "rate_budget_exceeded"