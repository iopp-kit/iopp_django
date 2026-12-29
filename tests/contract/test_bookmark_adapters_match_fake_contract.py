from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from iopp_http.state.bookmarks.models import Bookmark, BookmarkMode, ReplicationBound
from tests.testapp.models import BookmarkRecordModel

from iopp_django.adapters import DjangoBookmarkAdapter


def _compare_positions(left: Any, right: Any) -> int:
    if isinstance(left, dict) and isinstance(right, dict):
        for key in ("updated_at", "timestamp", "value"):
            if key in left and key in right:
                return _compare_positions(left[key], right[key])
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return (left > right) - (left < right)
    if isinstance(left, str) and isinstance(right, str):
        return (left > right) - (left < right)
    raise TypeError("bookmark positions must be comparable")


def _subtract_overlap(value: Any, overlap: timedelta) -> Any:
    if isinstance(value, datetime):
        return value - overlap
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return value
        return (parsed - overlap).isoformat()
    if isinstance(value, dict):
        adjusted = dict(value)
        for key in ("updated_at", "timestamp", "value"):
            if key in adjusted:
                adjusted[key] = _subtract_overlap(adjusted[key], overlap)
                return adjusted
    return value


class InMemoryBookmarkStore:
    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, BookmarkMode], Bookmark] = {}

    def get(self, provider: str, resource: str, mode: BookmarkMode) -> Bookmark | None:
        return self._rows.get((provider, resource, mode))

    def advance(
        self,
        provider: str,
        resource: str,
        mode: BookmarkMode,
        new_position: Any,
        *,
        overlap: timedelta = timedelta(minutes=5),
        only_if_monotonic: bool = True,
        correlation_id: str | None = None,
    ) -> None:
        del correlation_id
        existing = self.get(provider, resource, mode)
        now = datetime.now(tz=UTC)
        if (
            existing is not None
            and only_if_monotonic
            and _compare_positions(new_position, existing.position) < 0
        ):
            raise ValueError("bookmark position must advance monotonically")
        self._rows[(provider, resource, mode)] = Bookmark(
            provider=provider,
            resource=resource,
            mode=mode,
            position=new_position,
            overlap=overlap,
            last_success_at=now,
            updated_at=now,
        )

    def query_lower_bound(
        self,
        bookmark: Bookmark,
        overlap: timedelta | None = None,
    ) -> ReplicationBound:
        window = overlap or bookmark.overlap
        return ReplicationBound(value=_subtract_overlap(bookmark.position, window), inclusive=True)


@pytest.mark.django_db
def test_bookmark_adapters_match_fake_contract_with_overlap_window_returns_same_lower_bound() -> None:  # noqa: E501
    django_adapter = DjangoBookmarkAdapter(BookmarkRecordModel)
    fake_adapter = InMemoryBookmarkStore()
    overlap = timedelta(minutes=5)
    position = {"updated_at": "2026-01-01T00:10:00+00:00"}

    django_adapter.advance("acme", "contacts", BookmarkMode.INCREMENTAL, position, overlap=overlap)
    fake_adapter.advance("acme", "contacts", BookmarkMode.INCREMENTAL, position, overlap=overlap)

    django_bookmark = django_adapter.get("acme", "contacts", BookmarkMode.INCREMENTAL)
    fake_bookmark = fake_adapter.get("acme", "contacts", BookmarkMode.INCREMENTAL)
    assert django_bookmark is not None
    assert fake_bookmark is not None

    django_bound = django_adapter.query_lower_bound(django_bookmark)
    fake_bound = fake_adapter.query_lower_bound(fake_bookmark)
    assert django_bound == fake_bound


@pytest.mark.django_db
def test_bookmark_adapters_match_fake_contract_with_monotonic_guard_rejects_rewind() -> None:
    django_adapter = DjangoBookmarkAdapter(BookmarkRecordModel)
    fake_adapter = InMemoryBookmarkStore()

    django_adapter.advance("acme", "contacts", BookmarkMode.INCREMENTAL, 11)
    fake_adapter.advance("acme", "contacts", BookmarkMode.INCREMENTAL, 11)

    with pytest.raises(ValueError):
        django_adapter.advance("acme", "contacts", BookmarkMode.INCREMENTAL, 10)

    with pytest.raises(ValueError):
        fake_adapter.advance("acme", "contacts", BookmarkMode.INCREMENTAL, 10)
