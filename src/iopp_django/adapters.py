from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Generic, TypeVar

from django.db import connection, transaction
from django.db.models import Model, QuerySet
from django.utils import timezone
from iopp_http.observability.context import resolve_correlation_id
from iopp_http.state.bookmarks.models import Bookmark, BookmarkMode, ReplicationBound
from iopp_http.state.inbox.store import InboxProcessingState, PutResult, PutStatus
from iopp_http.state.outbox.keys import derive_idempotency_key
from iopp_http.state.outbox.models import OutboxState
from iopp_http.state.outbox.store import OutboxDraft
from iopp_http.transport.errors import IntegrationError

from iopp_django.abstract import AbstractBookmarkRecord, AbstractInboxRecord, AbstractOutboxRecord

InboxRecordT = TypeVar("InboxRecordT", bound=AbstractInboxRecord)
OutboxRecordT = TypeVar("OutboxRecordT", bound=AbstractOutboxRecord)
BookmarkRecordT = TypeVar("BookmarkRecordT", bound=AbstractBookmarkRecord)
ModelT = TypeVar("ModelT", bound=Model)


def _lock_queryset(queryset: QuerySet[ModelT]) -> QuerySet[ModelT]:
    if connection.features.has_select_for_update_skip_locked:
        return queryset.select_for_update(skip_locked=True)
    if connection.features.has_select_for_update:
        return queryset.select_for_update()
    return queryset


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


class DjangoClock:
    @staticmethod
    def utcnow() -> datetime:
        now = timezone.now()
        if now.tzinfo is None:
            return now.replace(tzinfo=UTC)
        return now


class DjangoInboxAdapter(Generic[InboxRecordT]):
    def __init__(
        self,
        model: type[InboxRecordT],
        *,
        tolerance: timedelta = timedelta(minutes=5),
        dispatcher: Callable[[str], None] | None = None,
    ) -> None:
        self._model = model
        self._tolerance = tolerance
        self._dispatcher = dispatcher

    def put_if_new(
        self,
        provider: str,
        delivery_id: str,
        body: bytes,
        *,
        correlation_id: str | None = None,
        resource: str | None = None,
    ) -> PutResult:
        correlation = resolve_correlation_id(correlation_id)
        payload_storage = "inline://" + base64.b64encode(body).decode("ascii")
        received_at = DjangoClock.utcnow()
        with transaction.atomic():
            row, created = self._model.objects.get_or_create(
                provider=provider,
                delivery_id=delivery_id,
                defaults={
                    "resource": resource,
                    "correlation_id": correlation,
                    "tolerance_deadline": received_at + self._tolerance,
                    "processing_state": InboxProcessingState.RECEIVED,
                    "payload_storage": payload_storage,
                    "created_at": received_at,
                    "updated_at": received_at,
                },
            )
        if created:
            return PutResult(
                status=PutStatus.CREATED,
                row_id=str(row.pk),
                processing_state=InboxProcessingState.RECEIVED,
            )
        return PutResult(
            status=PutStatus.DUPLICATE,
            row_id=str(row.pk),
            processing_state=InboxProcessingState.IGNORED_DUPLICATE,
        )

    def enqueue_processing(self, row_id: str) -> None:
        if self._dispatcher is not None:
            self._dispatcher(row_id)

    def claim_for_processing(
        self,
        limit: int,
        *,
        on_commit: Callable[[tuple[str, ...]], None] | None = None,
    ) -> list[InboxRecordT]:
        with transaction.atomic():
            rows = list(
                _lock_queryset(
                    self._model.objects.filter(
                        processing_state=InboxProcessingState.RECEIVED
                    ).order_by("created_at")
                )[:limit]
            )
            claimed_ids: list[str] = []
            now = DjangoClock.utcnow()
            for row in rows:
                row.processing_state = InboxProcessingState.PROCESSING
                row.updated_at = now
                row.save(update_fields=["processing_state", "updated_at"])
                claimed_ids.append(str(row.pk))
            if claimed_ids and on_commit is not None:
                frozen_ids = tuple(claimed_ids)
                transaction.on_commit(lambda: on_commit(frozen_ids))
        return rows

    def mark_processed(self, row_id: str) -> None:
        self._model.objects.filter(pk=row_id).update(
            processing_state=InboxProcessingState.PROCESSED,
            updated_at=DjangoClock.utcnow(),
        )

    def mark_failed(self, row_id: str, error: Exception) -> None:
        del error
        self._model.objects.filter(pk=row_id).update(
            processing_state=InboxProcessingState.FAILED,
            updated_at=DjangoClock.utcnow(),
        )

    def get(self, row_id: str) -> InboxRecordT | None:
        return self._model.objects.filter(pk=row_id).first()

    def backlog_metrics(self) -> tuple[int, float]:
        queryset = self._model.objects.exclude(processing_state=InboxProcessingState.PROCESSED)
        count = queryset.count()
        oldest = queryset.order_by("created_at").values_list("created_at", flat=True).first()
        if oldest is None:
            return count, 0.0
        oldest_at = oldest if oldest.tzinfo is not None else oldest.replace(tzinfo=UTC)
        age_seconds = max(0.0, (DjangoClock.utcnow() - oldest_at).total_seconds())
        return count, age_seconds


class DjangoOutboxAdapter(Generic[OutboxRecordT]):
    def __init__(
        self,
        model: type[OutboxRecordT],
        *,
        lease_ttl: timedelta = timedelta(minutes=5),
    ) -> None:
        self._model = model
        self._lease_ttl = lease_ttl

    def enqueue(self, entry: OutboxDraft, *, resource: str | None = None) -> OutboxRecordT:
        row = self._model.objects.create(
            id=entry.id,
            provider=entry.provider,
            operation=entry.operation,
            resource=resource,
            correlation_id=resolve_correlation_id(entry.correlation_id or None),
            idempotency_key=derive_idempotency_key(entry.id),
            payload_ref=entry.payload_ref,
            state=OutboxState.PENDING,
            created_at=DjangoClock.utcnow(),
            updated_at=DjangoClock.utcnow(),
        )
        return row

    def claim_batch(
        self,
        limit: int,
        *,
        on_commit: Callable[[tuple[str, ...]], None] | None = None,
    ) -> list[OutboxRecordT]:
        with transaction.atomic():
            rows = list(
                _lock_queryset(
                    self._model.objects.filter(state=OutboxState.PENDING).order_by("created_at")
                )[:limit]
            )
            claimed_ids: list[str] = []
            now = DjangoClock.utcnow()
            lease_until = now + self._lease_ttl
            for row in rows:
                row.state = OutboxState.IN_FLIGHT
                row.attempts += 1
                row.lease_until = lease_until
                row.updated_at = now
                row.save(update_fields=["state", "attempts", "lease_until", "updated_at"])
                claimed_ids.append(str(row.pk))
            if claimed_ids and on_commit is not None:
                frozen_ids = tuple(claimed_ids)
                transaction.on_commit(lambda: on_commit(frozen_ids))
        return rows

    def mark_sent(self, entry_id: str) -> None:
        self._model.objects.filter(pk=entry_id).update(
            state=OutboxState.SENT,
            lease_until=None,
            updated_at=DjangoClock.utcnow(),
        )

    def mark_failed(self, entry_id: str, error: IntegrationError, retryable: bool) -> None:
        next_state = OutboxState.PENDING if retryable else OutboxState.DEAD_LETTER
        self._model.objects.filter(pk=entry_id).update(
            last_error_kind=error.kind.value,
            state=next_state,
            lease_until=None,
            updated_at=DjangoClock.utcnow(),
        )

    def get(self, entry_id: str) -> OutboxRecordT | None:
        return self._model.objects.filter(pk=entry_id).first()


class DjangoBookmarkAdapter(Generic[BookmarkRecordT]):
    def __init__(self, model: type[BookmarkRecordT]) -> None:
        self._model = model

    def get(self, provider: str, resource: str, mode: BookmarkMode) -> Bookmark | None:
        row = (
            self._model.objects.filter(
                provider=provider, resource=resource, mode=mode.value
            ).first()
        )
        if row is None:
            return None
        last_success_at = row.last_success_at or DjangoClock.utcnow()
        return Bookmark(
            provider=row.provider,
            resource=row.resource,
            mode=BookmarkMode(row.mode),
            position=row.position,
            overlap=timedelta(seconds=row.overlap_seconds),
            last_success_at=last_success_at,
            updated_at=row.updated_at,
        )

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
        with transaction.atomic():
            row = _lock_queryset(
                self._model.objects.filter(provider=provider, resource=resource, mode=mode.value)
            ).first()
            now = DjangoClock.utcnow()
            if row is None:
                self._model.objects.create(
                    provider=provider,
                    resource=resource,
                    mode=mode.value,
                    position=new_position,
                    overlap_seconds=overlap.total_seconds(),
                    correlation_id=resolve_correlation_id(correlation_id),
                    last_success_at=now,
                    updated_at=now,
                )
                return
            if only_if_monotonic and _compare_positions(new_position, row.position) < 0:
                raise ValueError("bookmark position must advance monotonically")
            row.position = new_position
            row.overlap_seconds = overlap.total_seconds()
            row.correlation_id = resolve_correlation_id(correlation_id)
            row.last_success_at = now
            row.updated_at = now
            row.save(
                update_fields=[
                    "position",
                    "overlap_seconds",
                    "correlation_id",
                    "last_success_at",
                    "updated_at",
                ]
            )

    def query_lower_bound(
        self,
        bookmark: Bookmark,
        overlap: timedelta | None = None,
    ) -> ReplicationBound:
        window = overlap or bookmark.overlap
        return ReplicationBound(value=_subtract_overlap(bookmark.position, window), inclusive=True)
