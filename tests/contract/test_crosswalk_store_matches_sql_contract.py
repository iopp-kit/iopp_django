from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol
from uuid import uuid4

import pytest
from iopp.crosswalk.models import CrosswalkStatus, MatchMethod
from iopp.crosswalk.outcomes import Found, NotFound
from iopp.crosswalk.store import CrosswalkStore, SqlCrosswalkStore
from tests.testapp.models import CrosswalkRecordModel

from iopp_django.crosswalk import DjangoCrosswalkStore


class _StoreFactory(Protocol):
    def __call__(self) -> CrosswalkStore: ...


def _sql_factory() -> CrosswalkStore:
    return SqlCrosswalkStore.from_url("sqlite:///:memory:")


def _django_factory() -> CrosswalkStore:
    CrosswalkRecordModel.objects.all().delete()
    return DjangoCrosswalkStore(CrosswalkRecordModel)


_STORE_FACTORIES: dict[str, _StoreFactory] = {
    "sql": _sql_factory,
    "django": _django_factory,
}


@pytest.fixture(params=list(_STORE_FACTORIES.keys()))
def crosswalk_store(request: pytest.FixtureRequest) -> Iterator[CrosswalkStore]:
    factory = _STORE_FACTORIES[str(request.param)]
    store = factory()
    yield store
    if isinstance(store, DjangoCrosswalkStore):
        CrosswalkRecordModel.objects.all().delete()


@pytest.mark.django_db
def test_lookup_by_external_not_found(crosswalk_store: CrosswalkStore) -> None:
    outcome = crosswalk_store.lookup_by_external("acme", "contacts", "t1", "missing")

    assert isinstance(outcome, NotFound)
    assert outcome.external_id == "missing"


@pytest.mark.django_db
def test_link_then_lookup_by_external_found(crosswalk_store: CrosswalkStore) -> None:
    internal = uuid4()
    crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-9",
        internal_id=internal,
        match_method=MatchMethod.DETERMINISTIC,
        matched_by="test",
    )

    outcome = crosswalk_store.lookup_by_external("acme", "contacts", "t1", "ext-9")

    assert isinstance(outcome, Found)
    assert outcome.internal_id == internal


@pytest.mark.django_db
def test_link_active_idempotent_returns_same_row(crosswalk_store: CrosswalkStore) -> None:
    internal = uuid4()
    first = crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-idem",
        internal_id=internal,
        match_method=MatchMethod.CREATED_BY_US,
        matched_by="relay",
    )
    second = crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-idem",
        internal_id=internal,
        match_method=MatchMethod.CREATED_BY_US,
        matched_by="relay",
    )

    assert first.id == second.id


@pytest.mark.django_db
def test_lookup_by_internal_returns_active_and_retired(crosswalk_store: CrosswalkStore) -> None:
    internal = uuid4()
    active = crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-live",
        internal_id=internal,
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )
    crosswalk_store.archive_provider("acme")
    crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="ext-relinked",
        internal_id=internal,
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )

    rows = crosswalk_store.lookup_by_internal(internal, "acme", "contacts")

    assert len(rows) == 2
    statuses = {row.status for row in rows}
    assert CrosswalkStatus.RETIRED in statuses
    assert CrosswalkStatus.ACTIVE in statuses
    assert {row.id for row in rows} >= {active.id}


@pytest.mark.django_db
def test_archive_provider_retires_only_matching_provider(crosswalk_store: CrosswalkStore) -> None:
    crosswalk_store.link_active(
        provider="acme",
        entity="contacts",
        scope_key="t1",
        external_id="a",
        internal_id=uuid4(),
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )
    crosswalk_store.link_active(
        provider="other",
        entity="contacts",
        scope_key="t1",
        external_id="b",
        internal_id=uuid4(),
        match_method=MatchMethod.MANUAL,
        matched_by="ops",
    )

    retired = crosswalk_store.archive_provider("acme")

    assert retired == 1