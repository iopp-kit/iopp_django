from __future__ import annotations

import pytest
from django.contrib import admin, messages
from django.test import RequestFactory
from tests.testapp.models import SyncConflictRecord

from iopp_django.review.admin import (
    ConflictResolutionRequest,
    ResolutionResult,
    build_sync_conflict_admin,
)


@pytest.mark.django_db
def test_conflict_resolve_action_is_idempotent_on_second_identical_resolve(
    admin_user,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conflict = SyncConflictRecord.objects.create(
        provider="acme",
        entity="contact",
        field_name="email",
        phase="parallel_run",
        status="open",
        ours_value_masked="ours@example.com",
        theirs_value_masked="theirs@example.com",
    )
    hook_calls: list[ConflictResolutionRequest] = []

    def resolver(request: ConflictResolutionRequest) -> ResolutionResult:
        hook_calls.append(request)
        return ResolutionResult(status="success")

    admin_class = build_sync_conflict_admin(resolver_hook=resolver)
    model_admin = admin_class(SyncConflictRecord, admin.AdminSite())
    request = RequestFactory().post("/admin/testapp/syncconflictrecord/")
    request.user = admin_user
    captured_messages: list[tuple[str, int]] = []
    monkeypatch.setattr(
        model_admin,
        "message_user",
        lambda req, message, level=messages.INFO: captured_messages.append((str(message), level)),
    )

    action = model_admin.actions[0]
    queryset = SyncConflictRecord.objects.filter(pk=conflict.pk)
    action(model_admin, request, queryset)

    conflict.refresh_from_db()
    assert conflict.status == "resolved"
    assert conflict.resolution == "keep_ours"
    assert len(hook_calls) == 1

    action(model_admin, request, queryset)
    conflict.refresh_from_db()
    assert conflict.status == "resolved"
    assert len(hook_calls) == 1