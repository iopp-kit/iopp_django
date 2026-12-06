from __future__ import annotations

import pytest
from django.contrib import admin, messages
from django.test import RequestFactory
from tests.testapp.models import InboxRecordModel

from iopp_django.admin import ReplayActionRequest, ReplayActionResult, build_queue_admin


@pytest.mark.django_db
def test_admin_replay_action_dispatches_hook_with_selected_rows_calls_callback(
    admin_user,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = InboxRecordModel.objects.create(
        provider="acme",
        resource="contacts",
        correlation_id="corr-1",
        delivery_id="delivery-1",
        tolerance_deadline="2026-01-01T00:05:00+00:00",
        processing_state="failed",
        payload_storage="inline://e30=",
    )
    second = InboxRecordModel.objects.create(
        provider="acme",
        resource="contacts",
        correlation_id="corr-2",
        delivery_id="delivery-2",
        tolerance_deadline="2026-01-01T00:05:00+00:00",
        processing_state="failed",
        payload_storage="inline://e30=",
    )
    captured_requests: list[ReplayActionRequest] = []

    def replay_hook(request: ReplayActionRequest) -> list[ReplayActionResult]:
        captured_requests.append(request)
        return [ReplayActionResult(row_id=row_id, status="accepted") for row_id in request.row_ids]

    admin_class = build_queue_admin(queue_kind="inbox", replay_hook=replay_hook)
    model_admin = admin_class(InboxRecordModel, admin.AdminSite())
    request = RequestFactory().post("/admin/testapp/testinboxrecord/")
    request.user = admin_user
    captured_messages: list[tuple[str, int]] = []
    monkeypatch.setattr(
        model_admin,
        "message_user",
        lambda req, message, level=messages.INFO: captured_messages.append((str(message), level)),
    )

    action = model_admin.actions[0]
    queryset = InboxRecordModel.objects.filter(pk__in=[first.pk, second.pk]).order_by("delivery_id")
    action(model_admin, request, queryset)

    assert model_admin.list_filter == ("provider", "resource", "processing_state")
    assert len(captured_requests) == 1
    assert captured_requests[0].queue_kind == "inbox"
    assert captured_requests[0].actor == f"user:{admin_user.pk}"
    assert captured_requests[0].row_ids == (str(first.pk), str(second.pk))
    assert captured_messages == [("Replay accepted for 2 row(s).", messages.INFO)]
