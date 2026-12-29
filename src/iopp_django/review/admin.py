from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import ModelAdmin
from django.db.models import Model, QuerySet
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from iopp_http.observability.context import get_operation_context

from iopp_django.context import actor_from_user, bind_admin_action_context
from iopp_django.review.abstract import (
    AbstractParityDiffRecord,
    AbstractParityRunRecord,
    AbstractSyncConflictRecord,
    SyncConflictResolution,
    SyncConflictStatus,
)
from iopp_django.review.adapters import (
    CutoverSnapshotInputs,
    diff_classification_rank,
    evaluate_cutover_panel,
    format_masked_diff_column,
    format_threshold_summary,
)
from iopp_django.review.messages import (
    EMPTY_PARITY_RUNS_MESSAGE,
    EMPTY_SYNC_CONFLICTS_MESSAGE,
    STALE_PARITY_BANNER_TEMPLATE,
)

CONFLICT_RESOLVER_SETTING = "IOPP_CONFLICT_RESOLVER"

ConflictAction = Literal["keep_ours", "keep_theirs", "echo_dismiss"]
ResolutionStatus = Literal["success", "error", "noop"]


@dataclass(frozen=True, slots=True)
class ConflictResolutionRequest:
    conflict_id: str
    action: ConflictAction
    actor: str


@dataclass(frozen=True, slots=True)
class ResolutionResult:
    status: ResolutionStatus
    message: str | None = None


class ConflictResolverHook(Protocol):
    def __call__(self, request: ConflictResolutionRequest) -> ResolutionResult: ...


def _resolver_from_settings() -> ConflictResolverHook | None:
    path = getattr(settings, CONFLICT_RESOLVER_SETTING, None)
    if path is None:
        return None
    module_name, _, attr = path.rpartition(".")
    if not module_name:
        return None
    from importlib import import_module

    module = import_module(module_name)
    hook = getattr(module, attr)
    return hook  # type: ignore[return-value]


def _admin_changelist_url(*, app_label: str, model_name: str, query: dict[str, str]) -> str:
    base = reverse(f"admin:{app_label}_{model_name}_changelist")
    if not query:
        return base
    return f"{base}?{urlencode(query)}"


def parity_runs_changelist_url(
    *,
    app_label: str,
    model_name: str,
    provider: str,
) -> str:
    return _admin_changelist_url(
        app_label=app_label,
        model_name=model_name,
        query={"provider__exact": provider},
    )


def conflicts_changelist_url(
    *,
    app_label: str,
    model_name: str,
    provider: str,
) -> str:
    return _admin_changelist_url(
        app_label=app_label,
        model_name=model_name,
        query={"provider__exact": provider, "status__exact": SyncConflictStatus.OPEN},
    )


def inbox_changelist_url(
    *,
    app_label: str,
    model_name: str,
    provider: str,
) -> str:
    return _admin_changelist_url(
        app_label=app_label,
        model_name=model_name,
        query={"provider__exact": provider},
    )


class ReviewNavigationMixin:
    """Query-preserving admin URLs between queue and review changelists."""

    parity_run_app_label: str = "testapp"
    parity_run_model_name: str = "parityrunrecord"
    conflict_app_label: str = "testapp"
    conflict_model_name: str = "syncconflictrecord"
    inbox_app_label: str = "testapp"
    inbox_model_name: str = "inboxrecordmodel"


class ParityRunOperatorAdmin(ReviewNavigationMixin, ModelAdmin):
    list_display = (
        "started_at",
        "provider_link",
        "entity_set",
        "phase",
        "status_badge",
        "match_ratio",
        "orphan_count",
    )
    list_filter = ("provider", "phase", "status")
    search_fields = ("provider", "entity_set")
    ordering = ("-started_at",)
    readonly_fields = (
        "provider",
        "entity_set",
        "phase",
        "status",
        "match_ratio",
        "orphan_count",
        "started_at",
        "finished_at",
        "thresholds_json",
        "special_category",
        "threshold_summary_display",
        "cutover_gates_panel",
    )
    cutover_metrics: CutoverSnapshotInputs = CutoverSnapshotInputs(
        inbox_depth=0,
        outbox_depth=0,
        signoff_recorded=False,
        read_source="legacy",
        rollback_window_ready=False,
    )

    @admin.display(description="Provider", ordering="provider")
    def provider_link(self, obj: AbstractParityRunRecord) -> str:
        url = conflicts_changelist_url(
            app_label=self.conflict_app_label,
            model_name=self.conflict_model_name,
            provider=obj.provider,
        )
        return format_html('<a href="{}">{}</a>', url, obj.provider)

    @admin.display(description="Status", ordering="status")
    def status_badge(self, obj: AbstractParityRunRecord) -> str:
        return obj.status

    @admin.display(description="Thresholds vs actuals")
    def threshold_summary_display(self, obj: AbstractParityRunRecord) -> str:
        return format_threshold_summary(obj)

    @admin.display(description="Cutover gates")
    def cutover_gates_panel(self, obj: AbstractParityRunRecord) -> str:
        panel = evaluate_cutover_panel(obj, metrics=self.cutover_metrics)
        if panel.allowed:
            return panel.banner or "All cutover gates passed."
        rows = "".join(
            format_html(
                "<p><strong>{}</strong> ({}) — {}</p>",
                row.operator_label,
                row.machine_code,
                row.remediation,
            )
            for row in panel.rows
        )
        return format_html("{}{}", format_html("<p>{}</p>", panel.banner), rows)

    def changelist_view(self, request: HttpRequest, extra_context=None):
        extra_context = extra_context or {}
        if not self.get_queryset(request).exists() and not request.GET:
            extra_context["title"] = EMPTY_PARITY_RUNS_MESSAGE
        return super().changelist_view(request, extra_context=extra_context)

    def change_view(self, request: HttpRequest, object_id, form_url="", extra_context=None):
        obj = self.get_object(request, object_id)
        expected_phase = request.GET.get("expected_phase")
        if obj is not None and expected_phase and obj.phase != expected_phase:
            self.message_user(
                request,
                STALE_PARITY_BANNER_TEMPLATE.format(phase=expected_phase),
                level=messages.WARNING,
            )
        extra_context = extra_context or {}
        if obj is not None:
            preview = sorted(
                obj.diffs.all(),
                key=lambda row: diff_classification_rank(row.classification),
            )[:20]
            extra_context["diff_preview"] = preview
        return super().change_view(request, object_id, form_url, extra_context=extra_context)


class ParityDiffOperatorAdmin(ModelAdmin):
    list_display = (
        "record_key",
        "field_name",
        "classification",
        "ours_display",
        "theirs_display",
        "run",
    )
    list_filter = ("classification", "run")
    search_fields = ("record_key", "field_name")
    readonly_fields = (
        "run",
        "record_key",
        "field_name",
        "classification",
        "ours_display",
        "theirs_display",
    )

    def _run_special_category(self, obj: AbstractParityDiffRecord) -> bool:
        return bool(getattr(obj.run, "special_category", False))

    @admin.display(description="Ours")
    def ours_display(self, obj: AbstractParityDiffRecord) -> str:
        return format_masked_diff_column(
            obj.ours_masked,
            special_category=self._run_special_category(obj),
            classification=obj.classification,
        )

    @admin.display(description="Theirs")
    def theirs_display(self, obj: AbstractParityDiffRecord) -> str:
        return format_masked_diff_column(
            obj.theirs_masked,
            special_category=self._run_special_category(obj),
            classification=obj.classification,
        )


def make_conflict_resolve_action(
    *,
    action: ConflictAction,
    hook: ConflictResolverHook | None = None,
):
    label_map: dict[ConflictAction, str] = {
        "keep_ours": "Resolve: keep ours",
        "keep_theirs": "Resolve: keep theirs",
        "echo_dismiss": "Dismiss as echo",
    }

    def resolve_conflicts(
        modeladmin: ModelAdmin,
        request: HttpRequest,
        queryset: QuerySet[Model],
    ) -> None:
        resolver = hook or _resolver_from_settings()
        if resolver is None:
            modeladmin.message_user(
                request,
                f"Configure settings.{CONFLICT_RESOLVER_SETTING} before resolving conflicts.",
                level=messages.ERROR,
            )
            return
        resolved_count = 0
        for conflict in queryset:
            if not isinstance(conflict, AbstractSyncConflictRecord):
                continue
            if _conflict_already_settled(conflict, action=action):
                resolved_count += 1
                continue
            if conflict.status != SyncConflictStatus.OPEN:
                if _conflict_matches_resolution(conflict, action=action):
                    resolved_count += 1
                continue
            actor = actor_from_user(request.user)
            with bind_admin_action_context(
                request,
                provider=conflict.provider,
                operation=f"admin.resolve_conflict.{action}",
                resource=conflict.entity,
                related_ids={"conflict_id": conflict.pk},
            ):
                result = resolver(
                    ConflictResolutionRequest(
                        conflict_id=str(conflict.pk),
                        action=action,
                        actor=actor,
                    )
                )
            if result.status != "success":
                context = get_operation_context()
                correlation = context.correlation_id if context is not None else None
                suffix = f" (correlation {correlation})" if correlation else ""
                modeladmin.message_user(
                    request,
                    result.message or f"Resolver failed for conflict {conflict.pk}{suffix}",
                    level=messages.ERROR,
                )
                continue
            _apply_resolution(conflict, action=action, actor=actor)
            conflict.save(
                update_fields=["status", "resolution", "resolved_at", "resolved_by"],
            )
            resolved_count += 1
        modeladmin.message_user(
            request,
            f"Processed {resolved_count} conflict row(s) for action {action}.",
            level=messages.INFO,
        )

    resolve_conflicts.short_description = label_map[action]
    return resolve_conflicts


def _conflict_already_settled(
    conflict: AbstractSyncConflictRecord,
    *,
    action: ConflictAction,
) -> bool:
    return _conflict_matches_resolution(conflict, action=action)


def _conflict_matches_resolution(
    conflict: AbstractSyncConflictRecord,
    *,
    action: ConflictAction,
) -> bool:
    if action == "echo_dismiss":
        return (
            conflict.status == SyncConflictStatus.DISMISSED
            and conflict.resolution == SyncConflictResolution.ECHO_DISMISS
        )
    if action == "keep_ours":
        return (
            conflict.status == SyncConflictStatus.RESOLVED
            and conflict.resolution == SyncConflictResolution.KEEP_OURS
        )
    return (
        conflict.status == SyncConflictStatus.RESOLVED
        and conflict.resolution == SyncConflictResolution.KEEP_THEIRS
    )


def _apply_resolution(
    conflict: AbstractSyncConflictRecord,
    *,
    action: ConflictAction,
    actor: str,
) -> None:
    conflict.resolved_by = actor
    conflict.resolved_at = timezone.now()
    if action == "echo_dismiss":
        conflict.status = SyncConflictStatus.DISMISSED
        conflict.resolution = SyncConflictResolution.ECHO_DISMISS
        return
    conflict.status = SyncConflictStatus.RESOLVED
    if action == "keep_ours":
        conflict.resolution = SyncConflictResolution.KEEP_OURS
        return
    conflict.resolution = SyncConflictResolution.KEEP_THEIRS


class SyncConflictOperatorAdmin(ReviewNavigationMixin, ModelAdmin):
    list_display = (
        "opened_at",
        "provider_entity_field",
        "phase",
        "status",
        "resolution",
    )
    list_filter = ("provider", "status", "phase")
    search_fields = ("provider", "entity", "field_name")
    readonly_fields = (
        "provider",
        "entity",
        "field_name",
        "phase",
        "status",
        "ours_value_masked",
        "theirs_value_masked",
        "base_value_masked",
        "opened_at",
        "resolved_at",
        "resolution",
        "resolved_by",
        "compare_panel",
        "parity_link",
    )
    actions: list[object] = []

    @admin.display(description="Provider / entity / field")
    def provider_entity_field(self, obj: AbstractSyncConflictRecord) -> str:
        return f"{obj.provider} / {obj.entity} / {obj.field_name}"

    @admin.display(description="Compare (masked)")
    def compare_panel(self, obj: AbstractSyncConflictRecord) -> str:
        base = obj.base_value_masked or "—"
        return format_html(
            "<table><tr><th>Base</th><th>Ours</th><th>Theirs</th></tr>"
            "<tr><td>{}</td><td>{}</td><td>{}</td></tr></table>",
            base,
            obj.ours_value_masked or "••••",
            obj.theirs_value_masked or "••••",
        )

    @admin.display(description="Parity runs")
    def parity_link(self, obj: AbstractSyncConflictRecord) -> str:
        url = parity_runs_changelist_url(
            app_label=self.parity_run_app_label,
            model_name=self.parity_run_model_name,
            provider=obj.provider,
        )
        return format_html('<a href="{}">Parity runs for {}</a>', url, obj.provider)

    def changelist_view(self, request: HttpRequest, extra_context=None):
        extra_context = extra_context or {}
        if not self.get_queryset(request).exists() and not request.GET:
            extra_context["title"] = EMPTY_SYNC_CONFLICTS_MESSAGE
        return super().changelist_view(request, extra_context=extra_context)


def build_parity_run_admin(**kwargs: object) -> type[ParityRunOperatorAdmin]:
    class GeneratedParityRunAdmin(ParityRunOperatorAdmin):
        pass

    for key, value in kwargs.items():
        setattr(GeneratedParityRunAdmin, key, value)
    GeneratedParityRunAdmin.__name__ = "ParityRunOperatorAdminGenerated"
    return GeneratedParityRunAdmin


def build_parity_diff_admin(**kwargs: object) -> type[ParityDiffOperatorAdmin]:
    class GeneratedParityDiffAdmin(ParityDiffOperatorAdmin):
        pass

    for key, value in kwargs.items():
        setattr(GeneratedParityDiffAdmin, key, value)
    GeneratedParityDiffAdmin.__name__ = "ParityDiffOperatorAdminGenerated"
    return GeneratedParityDiffAdmin


def build_sync_conflict_admin(
    *,
    resolver_hook: ConflictResolverHook | None = None,
    **kwargs: object,
) -> type[SyncConflictOperatorAdmin]:
    class GeneratedSyncConflictAdmin(SyncConflictOperatorAdmin):
        pass

    GeneratedSyncConflictAdmin.actions = [
        make_conflict_resolve_action(action="keep_ours", hook=resolver_hook),
        make_conflict_resolve_action(action="keep_theirs", hook=resolver_hook),
        make_conflict_resolve_action(action="echo_dismiss", hook=resolver_hook),
    ]

    for key, value in kwargs.items():
        setattr(GeneratedSyncConflictAdmin, key, value)
    GeneratedSyncConflictAdmin.__name__ = "SyncConflictOperatorAdminGenerated"
    return GeneratedSyncConflictAdmin


def register_parity_run_admin(
    site: admin.AdminSite,
    model: type[Model],
    **kwargs: object,
) -> type[ParityRunOperatorAdmin]:
    admin_class = build_parity_run_admin(**kwargs)
    site.register(model, admin_class)
    return admin_class


def register_parity_diff_admin(
    site: admin.AdminSite,
    model: type[Model],
    **kwargs: object,
) -> type[ParityDiffOperatorAdmin]:
    admin_class = build_parity_diff_admin(**kwargs)
    site.register(model, admin_class)
    return admin_class


def register_sync_conflict_admin(
    site: admin.AdminSite,
    model: type[Model],
    *,
    resolver_hook: ConflictResolverHook | None = None,
    **kwargs: object,
) -> type[SyncConflictOperatorAdmin]:
    admin_class = build_sync_conflict_admin(resolver_hook=resolver_hook, **kwargs)
    site.register(model, admin_class)
    return admin_class


def queue_open_conflicts_link(
    *,
    provider: str,
    conflict_app_label: str,
    conflict_model_name: str,
) -> str:
    return conflicts_changelist_url(
        app_label=conflict_app_label,
        model_name=conflict_model_name,
        provider=provider,
    )