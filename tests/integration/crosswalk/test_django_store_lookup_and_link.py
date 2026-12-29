from __future__ import annotations

from uuid import uuid4

import pytest
from iopp_http.crosswalk.models import CrosswalkStatus, MatchMethod
from iopp_http.crosswalk.outcomes import Found, NotFound
from tests.testapp.models import CrosswalkRecordModel

from iopp_django.crosswalk import DjangoCrosswalkStore


@pytest.fixture
def django_crosswalk_store() -> DjangoCrosswalkStore:
    CrosswalkRecordModel.objects.all().delete()
    return DjangoCrosswalkStore(CrosswalkRecordModel)


@pytest.mark.django_db
def test_lookup_by_external_returns_not_found_when_unlinked(
    django_crosswalk_store: DjangoCrosswalkStore,
) -> None:
    outcome = django_crosswalk_store.lookup_by_external("acme", "contacts", "t1", "missing")

    assert isinstance(outcome, NotFound)


@pytest.mark.django_db
def test_link_active_and_lookup_round_trip(django_crosswalk_store: DjangoCrosswalkStore) -> None:
    internal = uuid4()
    row = django_crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-1",
        internal_id=internal,
        match_method=MatchMethod.CREATED_BY_US,
        matched_by="relay",
    )
    outcome = django_crosswalk_store.lookup_by_external("acme", "contacts", "t1", "ext-1")

    assert isinstance(outcome, Found)
    assert outcome.internal_id == internal
    assert row.status is CrosswalkStatus.ACTIVE


@pytest.mark.django_db
def test_link_active_is_idempotent(django_crosswalk_store: DjangoCrosswalkStore) -> None:
    internal = uuid4()
    first = django_crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-dup",
        internal_id=internal,
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )
    second = django_crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-dup",
        internal_id=internal,
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )

    assert first.id == second.id
    assert CrosswalkRecordModel.objects.filter(status=CrosswalkStatus.ACTIVE.value).count() == 1


@pytest.mark.django_db
def test_archive_provider_retires_active_rows(django_crosswalk_store: DjangoCrosswalkStore) -> None:
    django_crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-a",
        internal_id=uuid4(),
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )
    django_crosswalk_store.link_active(
        provider="acme",
        entity="deals",
        scope_key="t1",
        external_id="ext-b",
        internal_id=uuid4(),
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )

    retired = django_crosswalk_store.archive_provider("acme")

    assert retired == 2
    assert (
        CrosswalkRecordModel.objects.filter(
            provider="acme", status=CrosswalkStatus.ACTIVE.value
        ).count()
        == 0
    )