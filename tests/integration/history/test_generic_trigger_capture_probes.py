from __future__ import annotations

import json

import pytest
from django.db import connection
from django.utils import timezone
from tests.testapp.models import HistoryTrackedModel

from iopp_django.history import bind_history_context


@pytest.mark.django_db
def test_insert_creates_change_event_with_context(history_events) -> None:
    with bind_history_context(
        actor="integration:probe",
        correlation_id="corr-insert-1",
    ):
        row = HistoryTrackedModel.objects.create(name="alpha")

    events = history_events(table_name=HistoryTrackedModel._meta.db_table, pk=str(row.pk))
    assert len(events) == 1
    assert events[0]["actor"] == "integration:probe"
    assert events[0]["correlation_id"] == "corr-insert-1"
    new_payload = json.loads(str(events[0]["new"]))
    assert new_payload["name"] == "alpha"


@pytest.mark.django_db
def test_business_update_emits_event(history_events) -> None:
    row = HistoryTrackedModel.objects.create(name="before")
    with bind_history_context(actor="integration:probe", correlation_id="corr-update-1"):
        row.name = "after"
        row.save(update_fields=["name"])

    events = history_events(table_name=HistoryTrackedModel._meta.db_table, pk=str(row.pk))
    assert len(events) == 2
    latest = events[-1]
    assert json.loads(str(latest["old"]))["name"] == "before"
    assert json.loads(str(latest["new"]))["name"] == "after"


@pytest.mark.django_db
def test_bookkeeping_only_update_is_suppressed(history_events) -> None:
    row = HistoryTrackedModel.objects.create(name="stable", provider_etag="etag-1")
    with bind_history_context(actor="integration:probe", correlation_id="corr-book-1"):
        row.provider_etag = "etag-2"
        row.save(update_fields=["provider_etag"])

    events = history_events(table_name=HistoryTrackedModel._meta.db_table, pk=str(row.pk))
    assert len(events) == 1


@pytest.mark.django_db
def test_queryset_update_emits_per_row_events(history_events) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("QuerySet.update capture probe requires PostgreSQL triggers")

    first = HistoryTrackedModel.objects.create(name="one")
    second = HistoryTrackedModel.objects.create(name="two")
    with bind_history_context(actor="integration:probe", correlation_id="corr-bulk-1"):
        HistoryTrackedModel.objects.filter(pk__in=[first.pk, second.pk]).update(name="bulk")

    events = history_events(table_name=HistoryTrackedModel._meta.db_table)
    assert len(events) >= 4


@pytest.mark.django_db
def test_upsert_emits_event_when_business_field_changes(history_events) -> None:
    if connection.vendor != "postgresql":
        pytest.skip("Upsert capture probe requires PostgreSQL ON CONFLICT trigger path")

    now = timezone.now()
    with bind_history_context(actor="integration:probe", correlation_id="corr-upsert-1"):
        HistoryTrackedModel.objects.bulk_create(
            [
                HistoryTrackedModel(
                    id=99,
                    name="upsert-me",
                    updated_at=now,
                    synced_at=now,
                )
            ],
            update_conflicts=True,
            update_fields=["name"],
            unique_fields=["id"],
        )
        HistoryTrackedModel.objects.bulk_create(
            [
                HistoryTrackedModel(
                    id=99,
                    name="upsert-changed",
                    updated_at=now,
                    synced_at=now,
                )
            ],
            update_conflicts=True,
            update_fields=["name"],
            unique_fields=["id"],
        )

    events = history_events(table_name=HistoryTrackedModel._meta.db_table, pk="99")
    assert events