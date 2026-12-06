from __future__ import annotations

import json

import pytest
from django.contrib import admin, messages
from django.test import RequestFactory
from tests.testapp.models import BookmarkRecordModel

from iopp_django.admin import BookmarkRewindRequest, BookmarkRewindResult, build_bookmark_admin


@pytest.mark.django_db
def test_admin_rewind_action_blocks_when_guard_fails_reports_reason(
    admin_user,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bookmark = BookmarkRecordModel.objects.create(
        provider="acme",
        resource="contacts",
        mode="incremental",
        position={"updated_at": "2026-01-01T00:10:00+00:00"},
        overlap_seconds=300.0,
    )
    captured_requests: list[BookmarkRewindRequest] = []

    def rewind_hook(request: BookmarkRewindRequest) -> BookmarkRewindResult:
        captured_requests.append(request)
        return BookmarkRewindResult(status="blocked", blocked_reason="retention-window")

    admin_class = build_bookmark_admin(rewind_hook=rewind_hook)
    model_admin = admin_class(BookmarkRecordModel, admin.AdminSite())
    request = RequestFactory().post(
        "/admin/testapp/testbookmarkrecord/",
        data={"target_position": json.dumps({"updated_at": "2025-12-01T00:00:00+00:00"})},
    )
    request.user = admin_user
    captured_messages: list[tuple[str, int]] = []
    monkeypatch.setattr(
        model_admin,
        "message_user",
        lambda req, message, level=messages.INFO: captured_messages.append((str(message), level)),
    )

    action = model_admin.actions[0]
    action(model_admin, request, BookmarkRecordModel.objects.filter(pk=bookmark.pk))

    assert captured_requests == [
        BookmarkRewindRequest(
            provider="acme",
            resource="contacts",
            target_position={"updated_at": "2025-12-01T00:00:00+00:00"},
            actor=f"user:{admin_user.pk}",
        )
    ]
    assert captured_messages == [
        (
            "Rewound 0 bookmark(s); blocked 1: retention-window",
            messages.WARNING,
        )
    ]
