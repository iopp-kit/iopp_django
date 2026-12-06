from __future__ import annotations

from django.contrib import admin
from django.contrib.admin import ModelAdmin
from django.db.models import Model
from django.http import HttpRequest


class CrosswalkAdminMixin:
    """Metadata-only operator list views; no mapping mutations in v1."""

    list_display = (
        "id",
        "provider",
        "entity",
        "scope_key",
        "external_id_kind",
        "external_id",
        "internal_id",
        "status",
        "match_method",
        "matched_at",
        "updated_at",
    )
    list_filter = ("provider", "entity", "status")
    search_fields = ("external_id", "internal_id", "provider", "entity")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Model | None = None) -> bool:
        return False


def build_crosswalk_admin() -> type[ModelAdmin]:
    class GeneratedCrosswalkAdmin(CrosswalkAdminMixin, ModelAdmin):
        pass

    GeneratedCrosswalkAdmin.__name__ = "CrosswalkOperatorAdmin"
    return GeneratedCrosswalkAdmin


def register_crosswalk_admin(
    site: admin.AdminSite,
    model: type[Model],
) -> type[ModelAdmin]:
    admin_class = build_crosswalk_admin()
    site.register(model, admin_class)
    return admin_class