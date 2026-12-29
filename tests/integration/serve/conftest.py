from __future__ import annotations

import json

import pytest
from django.http import HttpResponse
from iopp_http.lifecycle import Direction, Lifecycle, ProviderManifest
from iopp_http.serve import (
    ServeContinuationPolicy,
    ServeDirectionPolicy,
    ServeRequestScope,
    define_serve_capability,
)


def response_json(response: HttpResponse) -> dict[str, object]:
    return json.loads(response.content.decode("utf-8"))


@pytest.fixture
def acme_serve_scope() -> ServeRequestScope:
    return ServeRequestScope(
        audience="partner",
        tenant_boundary="t1",
        field_set_name="events",
        auth_context_ref="cred",
    )


@pytest.fixture
def acme_serve_capability(acme_serve_scope: ServeRequestScope) -> object:
    return define_serve_capability(
        provider="acme",
        lifecycle="permanent",
        resource_name="events",
        scope_policy=acme_serve_scope,
        continuation_policy=ServeContinuationPolicy(
            mode="paginated_feed",
            supports_continuation=True,
            supports_restart=False,
            invalid_cursor_outcome="restart_required",
        ),
        gating_policy=ServeDirectionPolicy(
            lifecycle_kind="permanent",
            direction_enabled=True,
            read_source="n/a",
            scope_allowed=True,
        ),
    )


@pytest.fixture
def acme_serve_manifest() -> ProviderManifest:
    return ProviderManifest(
        provider_name="acme",
        lifecycle=Lifecycle.PERMANENT,
        directions=frozenset({Direction.SERVE}),
    )