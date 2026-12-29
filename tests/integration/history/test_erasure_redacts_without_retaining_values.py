from __future__ import annotations

import json

import pytest
from iopp_http.history.erasure import (
    ErasureActionKind,
    ErasurePlanningContext,
    ErasureTarget,
    plan_erasure,
)
from tests.testapp.models import HistoryTrackedModel

from iopp_django.history import DjangoErasureExecutor, bind_history_context
from iopp_django.history.triggers import fetch_change_events


@pytest.mark.django_db
def test_erasure_redacts_without_retaining_values() -> None:
    secret_email = "alice@example.com"
    with bind_history_context(actor="system:erasure", correlation_id="corr-erase-1"):
        row = HistoryTrackedModel.objects.create(name=secret_email)

    events_before = fetch_change_events(
        table_name=HistoryTrackedModel._meta.db_table,
        pk=str(row.pk),
    )
    assert events_before
    assert secret_email in json.dumps(events_before[0])

    plan = plan_erasure(
        "subject-erasure-1",
        ErasurePlanningContext(
            history_targets=(
                ErasureTarget(
                    store="change_event",
                    action=ErasureActionKind.REDACT,
                    field_names=("name",),
                ),
            ),
            protected_field_values={"name": secret_email},
        ),
    )
    executor = DjangoErasureExecutor()
    results = executor.execute(plan)

    payload = json.dumps([result.__dict__ for result in results])
    assert secret_email not in payload
    events_after = fetch_change_events(
        table_name=HistoryTrackedModel._meta.db_table,
        pk=str(row.pk),
    )
    assert secret_email not in json.dumps(events_after)
    assert "[redacted]" in json.dumps(events_after)