from __future__ import annotations

from django.contrib import admin
from django.contrib.admin import ModelAdmin
from django.db.models import Model
from django.http import HttpRequest


class HistoryManifestAdminMixin:
    """Read-only operator views for archive manifest metadata."""

    list_display = (
        "id",
        "retention_class",
        "partition_from",
        "partition_to",
        "export_uri",
        "checksum",
        "record_count",
        "exported_at",
        "correlation_id",
    )
    list_filter = ("retention_class",)
    search_fields = ("export_uri", "checksum", "correlation_id")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False


def build_history_manifest_admin() -> type[ModelAdmin]:
    class GeneratedHistoryManifestAdmin(HistoryManifestAdminMixin, ModelAdmin):
        pass

    GeneratedHistoryManifestAdmin.__name__ = "HistoryManifestOperatorAdmin"
    return GeneratedHistoryManifestAdmin


def register_history_manifest_admin(
    site: admin.AdminSite,
    model: type[Model],
) -> type[ModelAdmin]:
    admin_class = build_history_manifest_admin()
    site.register(model, admin_class)
    return admin_class