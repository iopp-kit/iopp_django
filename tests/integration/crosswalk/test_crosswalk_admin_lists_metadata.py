from __future__ import annotations

from uuid import uuid4

import pytest
from django.contrib.admin.sites import AdminSite
from tests.testapp.models import CrosswalkRecordModel

from iopp_django.crosswalk import register_crosswalk_admin


@pytest.mark.django_db
def test_crosswalk_admin_lists_metadata_columns_only() -> None:
    site = AdminSite()
    admin_class = register_crosswalk_admin(site, CrosswalkRecordModel)
    model_admin = admin_class(CrosswalkRecordModel, site)

    assert model_admin.list_filter == ("provider", "entity", "status")
    assert "external_id" in model_admin.list_display
    assert "internal_id" in model_admin.list_display
    assert "provider" in model_admin.list_display
    forbidden = {"body", "payload", "payload_ref", "payload_storage"}
    assert forbidden.isdisjoint(set(model_admin.list_display))


@pytest.mark.django_db
def test_crosswalk_admin_is_read_only() -> None:
    admin_class = register_crosswalk_admin(AdminSite(), CrosswalkRecordModel)
    model_admin = admin_class(CrosswalkRecordModel, None)
    request = None

    CrosswalkRecordModel.objects.create(
        id=uuid4(),
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="e1",
        internal_id=uuid4(),
        status="active",
        match_method="manual",
        matched_by="ops",
    )

    assert model_admin.has_add_permission(request) is False
    assert model_admin.has_change_permission(request) is False
    assert model_admin.has_delete_permission(request) is False
    assert model_admin.get_queryset(request).count() == 1