from __future__ import annotations

from datetime import UTC, datetime

import pytest
from django.test import RequestFactory
from iopp_http.observability.context import get_operation_context
from iopp_http.serve import ServedReadOutcome, issue_serve_cursor
from tests.integration.serve.conftest import response_json
from tests.testapp.models import OutboxRecordModel

from iopp_django.serve import ServeViewSettings, create_django_serve_view


@pytest.mark.django_db
def test_serve_view_paginates_with_valid_cursor(
    acme_serve_capability: object,
    acme_serve_manifest: object,
    acme_serve_scope: object,
) -> None:
    calls: list[object | None] = []
    context_checks: list[str] = []

    class Auth:
        def __call__(self, _request: object) -> None:
            return None

    class Reader:
        def __call__(
            self,
            _request: object,
            *,
            scope: object,
            cursor: object | None,
            correlation_ref: str,
        ) -> ServedReadOutcome:
            calls.append(cursor)
            current = get_operation_context()
            assert current is not None
            context_checks.append(current.direction)
            now = datetime(2026, 1, 1, tzinfo=UTC)
            if cursor is None:
                return ServedReadOutcome(
                    status="served",
                    records_returned=2,
                    next_cursor=issue_serve_cursor(
                        scope=scope,  # type: ignore[arg-type]
                        position_marker="001",
                        issued_at=now,
                        expires_at=None,
                        rewind_allowed=False,
                        terminal=False,
                    ),
                    correlation_ref=correlation_ref,
                )
            return ServedReadOutcome(
                status="served",
                records_returned=1,
                correlation_ref=correlation_ref,
            )

    view = create_django_serve_view(
        settings=ServeViewSettings(
            capability=acme_serve_capability,  # type: ignore[arg-type]
            auth_hook=Auth(),
            read_callback=Reader(),
            manifest=acme_serve_manifest,  # type: ignore[arg-type]
        )
    )
    factory = RequestFactory()
    first = factory.get("/integrations/acme/events/")
    first_response = view(first)

    assert first_response.status_code == 200
    first_body = response_json(first_response)
    assert first_body["status"] == "served"
    assert first_body["records_returned"] == 2
    token = first_body.get("continuation_token")
    assert isinstance(token, str) and token

    second = factory.get("/integrations/acme/events/", data={"cursor": token})
    second_response = view(second)

    assert second_response.status_code == 200
    second_body = response_json(second_response)
    assert second_body["status"] == "served"
    assert second_body["records_returned"] == 1
    assert OutboxRecordModel.objects.count() == 0
    assert len(calls) == 2
    assert context_checks == ["serve", "serve"]