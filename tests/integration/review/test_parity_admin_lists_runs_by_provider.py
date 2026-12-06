from __future__ import annotations

from decimal import Decimal

import pytest
from tests.testapp.models import ParityRunRecord

from iopp_django.review.admin import build_parity_run_admin


@pytest.mark.django_db
def test_parity_admin_lists_runs_by_provider_filters_provider_column() -> None:
    ParityRunRecord.objects.create(
        provider="acme",
        entity_set="contacts",
        phase="parallel_run",
        status="fail",
        match_ratio=Decimal("0.9100"),
        orphan_count=3,
    )
    ParityRunRecord.objects.create(
        provider="other",
        entity_set="contacts",
        phase="parallel_run",
        status="pass",
        match_ratio=Decimal("0.9900"),
        orphan_count=0,
    )

    admin_class = build_parity_run_admin()
    model_admin = admin_class(ParityRunRecord, None)

    assert "provider" in model_admin.list_filter
    acme_only = ParityRunRecord.objects.filter(provider="acme")
    assert acme_only.count() == 1
    assert model_admin.get_queryset(None).count() == 2