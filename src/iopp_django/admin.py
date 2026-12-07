from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal, Protocol

from django.contrib import admin, messages
from django.contrib.admin import ModelAdmin
from django.db.models import Model, QuerySet
from django.http import HttpRequest

from iopp_django.context import actor_from_user, bind_admin_action_context

QueueKind = Literal["inbox", "outbox", "dead_letter"]
ActionStatus = Literal["accepted", "blocked"]


@dataclass(slots=True, frozen=True)
class ReplayActionRequest:
    queue_kind: QueueKind
    row_ids: tuple[str, ...]
    actor: str
    reason: str | None = None


@dataclass(slots=True, frozen=True)
class ReplayActionResult:
    row_id: str
    status: ActionStatus
    blocked_reason: str | None = None


@dataclass(slots=True, frozen=True)
class BookmarkRewindRequest:
    provider: str
    resource: str
    target_position: object
    actor: str


@dataclass(slots=True, frozen=True)
class BookmarkRewindResult:
    status: ActionStatus
    blocked_reason: str | None = None


class ReplayHook(Protocol):
    def __call__(self, request: ReplayActionRequest) -> Iterable[ReplayActionResult]: ...


class RewindHook(Protocol):
    def __call__(self, request: BookmarkRewindRequest) -> BookmarkRewindResult: ...


class QueueOperatorAdmin(ModelAdmin):
    list_display = ("id", "provider", "resource", "correlation_id", "created_at")
    search_fields = ("provider", "resource", "correlation_id")


class BookmarkOperatorAdmin(ModelAdmin):
    list_display = ("id", "provider", "resource", "mode", "updated_at")
    list_filter = ("provider", "resource", "mode")
    search_fields = ("provider", "resource", "correlation_id")


def _queue_state_field(queue_kind: QueueKind) -> str:
    if queue_kind == "inbox":
        return "processing_state"
    if queue_kind == "outbox":
        return "state"
    return "status"


def make_replay_action(*, queue_kind: QueueKind, hook: ReplayHook):
    def replay_selected_rows(
        modeladmin: ModelAdmin,
        request: HttpRequest,
        queryset: QuerySet[Model],
    ) -> None:
        row_ids = tuple(str(value) for value in queryset.values_list("pk", flat=True))
        if not row_ids:
            modeladmin.message_user(
                request,
                "No rows were selected for replay.",
                level=messages.WARNING,
            )
            return

        actor = actor_from_user(request.user)
        first_row = queryset.first()
        provider = str(getattr(first_row, "provider", "operator"))
        resource = getattr(first_row, "resource", None)
        with bind_admin_action_context(
            request,
            provider=provider,
            operation=f"admin.replay.{queue_kind}",
            resource=resource,
            related_ids={"row_count": len(row_ids)},
        ):
            results = tuple(
                hook(
                    ReplayActionRequest(
                        queue_kind=queue_kind,
                        row_ids=row_ids,
                        actor=actor,
                        reason=request.POST.get("reason"),
                    )
                )
            )
        blocked = [result for result in results if result.status == "blocked"]
        accepted = len(results) - len(blocked)
        if blocked:
            blocked_reasons = ", ".join(
                reason for reason in (result.blocked_reason for result in blocked) if reason
            )
            modeladmin.message_user(
                request,
                (
                    f"Replay accepted for {accepted} row(s); "
                    f"blocked {len(blocked)} row(s): {blocked_reasons}"
                ),
                level=messages.WARNING,
            )
            return
        modeladmin.message_user(
            request,
            f"Replay accepted for {accepted} row(s).",
            level=messages.INFO,
        )

    replay_selected_rows.short_description = "Replay selected rows"
    return replay_selected_rows


def make_rewind_action(*, hook: RewindHook):
    def rewind_selected_bookmarks(
        modeladmin: ModelAdmin,
        request: HttpRequest,
        queryset: QuerySet[Model],
    ) -> None:
        raw_target = request.POST.get("target_position")
        if raw_target is None:
            modeladmin.message_user(
                request,
                "Missing target_position JSON payload for rewind.",
                level=messages.ERROR,
            )
            return
        target_position = json.loads(raw_target)
        actor = actor_from_user(request.user)
        blocked_reasons: list[str] = []
        rewound = 0
        for bookmark in queryset:
            with bind_admin_action_context(
                request,
                provider=str(getattr(bookmark, "provider", "operator")),
                operation="admin.rewind.bookmark",
                resource=getattr(bookmark, "resource", None),
                related_ids={"bookmark_id": bookmark.pk},
            ):
                result = hook(
                    BookmarkRewindRequest(
                        provider=str(getattr(bookmark, "provider")),
                        resource=str(getattr(bookmark, "resource")),
                        target_position=target_position,
                        actor=actor,
                    )
                )
            if result.status == "blocked":
                blocked_reasons.append(result.blocked_reason or "blocked")
                continue
            rewound += 1
        if blocked_reasons:
            modeladmin.message_user(
                request,
                (
                    f"Rewound {rewound} bookmark(s); blocked {len(blocked_reasons)}: "
                    f"{', '.join(blocked_reasons)}"
                ),
                level=messages.WARNING,
            )
            return
        modeladmin.message_user(
            request,
            f"Rewound {rewound} bookmark(s).",
            level=messages.INFO,
        )

    rewind_selected_bookmarks.short_description = "Rewind selected bookmarks"
    return rewind_selected_bookmarks


def build_queue_admin(
    *, queue_kind: QueueKind, replay_hook: ReplayHook
) -> type[QueueOperatorAdmin]:
    state_field = _queue_state_field(queue_kind)
    action = make_replay_action(queue_kind=queue_kind, hook=replay_hook)

    class GeneratedQueueAdmin(QueueOperatorAdmin):
        actions = [action]
        list_filter = ("provider", "resource", state_field)

    GeneratedQueueAdmin.__name__ = f"{queue_kind.title().replace('_', '')}OperatorAdmin"
    return GeneratedQueueAdmin


def build_bookmark_admin(*, rewind_hook: RewindHook) -> type[BookmarkOperatorAdmin]:
    action = make_rewind_action(hook=rewind_hook)

    class GeneratedBookmarkAdmin(BookmarkOperatorAdmin):
        actions = [action]

    GeneratedBookmarkAdmin.__name__ = "BookmarkOperatorAdminGenerated"
    return GeneratedBookmarkAdmin


def register_queue_admin(
    site: admin.AdminSite,
    model: type[Model],
    *,
    queue_kind: QueueKind,
    replay_hook: ReplayHook,
) -> type[QueueOperatorAdmin]:
    admin_class = build_queue_admin(queue_kind=queue_kind, replay_hook=replay_hook)
    site.register(model, admin_class)
    return admin_class


def register_bookmark_admin(
    site: admin.AdminSite,
    model: type[Model],
    *,
    rewind_hook: RewindHook,
) -> type[BookmarkOperatorAdmin]:
    admin_class = build_bookmark_admin(rewind_hook=rewind_hook)
    site.register(model, admin_class)
    return admin_class
