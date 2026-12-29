from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from iopp_http._persistence import utcnow
from iopp_http.observability.context import resolve_correlation_id
from iopp_http.state.inbox.store import InboxProcessingState, PutResult, PutStatus
from iopp_http.state.outbox import OutboxDraft, OutboxState, RelayPolicy, run_relay_once
from iopp_http.state.outbox.keys import derive_idempotency_key
from iopp_http.transport.errors import IntegrationError
from tests.testapp.models import InboxRecordModel, OutboxRecordModel

from iopp_django.adapters import DjangoInboxAdapter, DjangoOutboxAdapter


@dataclass(slots=True)
class FakeInboxRow:
    id: str
    provider: str
    delivery_id: str
    correlation_id: str
    processing_state: InboxProcessingState


class InMemoryInboxAdapter:
    def __init__(self) -> None:
        self._rows: dict[tuple[str, str], FakeInboxRow] = {}

    def put_if_new(
        self,
        provider: str,
        delivery_id: str,
        body: bytes,
        *,
        correlation_id: str | None = None,
        resource: str | None = None,
    ) -> PutResult:
        del body, resource
        key = (provider, delivery_id)
        if key in self._rows:
            row = self._rows[key]
            return PutResult(
                status=PutStatus.DUPLICATE,
                row_id=row.id,
                processing_state=InboxProcessingState.IGNORED_DUPLICATE,
            )
        row = FakeInboxRow(
            id=str(uuid4()),
            provider=provider,
            delivery_id=delivery_id,
            correlation_id=resolve_correlation_id(correlation_id),
            processing_state=InboxProcessingState.RECEIVED,
        )
        self._rows[key] = row
        return PutResult(
            status=PutStatus.CREATED,
            row_id=row.id,
            processing_state=InboxProcessingState.RECEIVED,
        )

    def get(self, row_id: str) -> FakeInboxRow | None:
        for row in self._rows.values():
            if row.id == row_id:
                return row
        return None


@dataclass(slots=True)
class FakeOutboxRow:
    id: UUID
    provider: str
    operation: str
    correlation_id: str
    payload_ref: dict[str, Any]
    idempotency_key: str
    state: OutboxState = OutboxState.PENDING
    attempts: int = 0
    last_error_kind: str | None = None
    created_at: Any = field(default_factory=utcnow)


class InMemoryOutboxAdapter:
    def __init__(self) -> None:
        self._rows: dict[UUID, FakeOutboxRow] = {}

    def enqueue(self, entry: OutboxDraft, *, resource: str | None = None) -> FakeOutboxRow:
        del resource
        row = FakeOutboxRow(
            id=entry.id,
            provider=entry.provider,
            operation=entry.operation,
            correlation_id=resolve_correlation_id(entry.correlation_id or None),
            payload_ref=entry.payload_ref,
            idempotency_key=derive_idempotency_key(entry.id),
        )
        self._rows[row.id] = row
        return row

    def claim_batch(self, limit: int) -> list[FakeOutboxRow]:
        rows = [
            row
            for row in sorted(self._rows.values(), key=lambda candidate: candidate.created_at)
            if row.state is OutboxState.PENDING
        ][:limit]
        for row in rows:
            row.state = OutboxState.IN_FLIGHT
            row.attempts += 1
        return rows

    def mark_sent(self, entry_id: str | UUID) -> None:
        self._rows[UUID(str(entry_id))].state = OutboxState.SENT

    def mark_failed(self, entry_id: str | UUID, error: IntegrationError, retryable: bool) -> None:
        row = self._rows[UUID(str(entry_id))]
        row.last_error_kind = error.kind.value
        row.state = OutboxState.PENDING if retryable else OutboxState.DEAD_LETTER

    def get(self, entry_id: str | UUID) -> FakeOutboxRow | None:
        return self._rows.get(UUID(str(entry_id)))


@pytest.mark.django_db
def test_queue_adapters_match_fake_contract_with_duplicate_inbox_put_preserves_first_row() -> None:
    django_adapter = DjangoInboxAdapter(InboxRecordModel)
    fake_adapter = InMemoryInboxAdapter()
    body = b'{"ok":true}'

    django_first = django_adapter.put_if_new("acme", "delivery-1", body, correlation_id="corr-1")
    django_second = django_adapter.put_if_new("acme", "delivery-1", body, correlation_id="corr-2")
    fake_first = fake_adapter.put_if_new("acme", "delivery-1", body, correlation_id="corr-1")
    fake_second = fake_adapter.put_if_new("acme", "delivery-1", body, correlation_id="corr-2")

    assert django_first.status == fake_first.status == PutStatus.CREATED
    assert django_second.status == fake_second.status == PutStatus.DUPLICATE
    assert django_second.processing_state == fake_second.processing_state
    assert django_first.row_id == django_second.row_id
    assert fake_first.row_id == fake_second.row_id

    django_row = django_adapter.get(str(django_first.row_id))
    fake_row = fake_adapter.get(str(fake_first.row_id))
    assert django_row is not None
    assert fake_row is not None
    assert django_row.correlation_id == fake_row.correlation_id == "corr-1"


@pytest.mark.django_db
def test_queue_adapters_match_fake_contract_with_outbox_relay_reuses_same_idempotency_key() -> None:
    django_adapter = DjangoOutboxAdapter(OutboxRecordModel)
    fake_adapter = InMemoryOutboxAdapter()
    draft = OutboxDraft(
        provider="acme",
        operation="contacts.create",
        correlation_id="corr-1",
        payload_ref={"id": "123"},
    )

    django_row = django_adapter.enqueue(draft)
    fake_row = fake_adapter.enqueue(draft)
    django_seen_keys: set[str] = set()
    fake_seen_keys: set[str] = set()

    assert run_relay_once(
        lambda claimed, *, idempotency_key: django_seen_keys.add(idempotency_key),
        store=django_adapter,  # type: ignore[arg-type]
    ) == 1
    assert run_relay_once(
        lambda claimed, *, idempotency_key: fake_seen_keys.add(idempotency_key),
        store=fake_adapter,  # type: ignore[arg-type]
    ) == 1

    django_pending = OutboxRecordModel.objects.get(pk=django_row.pk)
    django_pending.state = OutboxState.PENDING
    django_pending.created_at = utcnow() - timedelta(seconds=1)
    django_pending.save(update_fields=["state", "created_at"])

    fake_pending = fake_adapter.get(fake_row.id)
    assert fake_pending is not None
    fake_pending.state = OutboxState.PENDING
    fake_pending.created_at = utcnow() - timedelta(seconds=1)

    assert run_relay_once(
        lambda claimed, *, idempotency_key: django_seen_keys.add(idempotency_key),
        store=django_adapter,  # type: ignore[arg-type]
    ) == 1
    assert run_relay_once(
        lambda claimed, *, idempotency_key: fake_seen_keys.add(idempotency_key),
        store=fake_adapter,  # type: ignore[arg-type]
    ) == 1

    assert django_seen_keys == fake_seen_keys == {derive_idempotency_key(draft.id)}
    assert OutboxRecordModel.objects.get(pk=django_row.pk).state == OutboxState.SENT
    assert fake_adapter.get(fake_row.id) is not None
    assert fake_adapter.get(fake_row.id).state == OutboxState.SENT


@pytest.mark.django_db
def test_queue_adapters_match_fake_contract_with_expired_outbox_row_marks_dead_letter() -> None:
    django_adapter = DjangoOutboxAdapter(OutboxRecordModel)
    fake_adapter = InMemoryOutboxAdapter()
    draft = OutboxDraft(
        provider="acme",
        operation="contacts.create",
        correlation_id="corr-1",
        payload_ref={"id": "expired"},
    )

    django_row = django_adapter.enqueue(draft)
    fake_row = fake_adapter.enqueue(draft)
    OutboxRecordModel.objects.filter(pk=django_row.pk).update(
        created_at=utcnow() - timedelta(days=2),
        state=OutboxState.PENDING,
    )
    fake_row.created_at = utcnow() - timedelta(days=2)

    django_delivered = run_relay_once(
        lambda claimed, *, idempotency_key: None,
        store=django_adapter,  # type: ignore[arg-type]
        policy=RelayPolicy(max_entry_age=timedelta(days=1)),
    )
    fake_delivered = run_relay_once(
        lambda claimed, *, idempotency_key: None,
        store=fake_adapter,  # type: ignore[arg-type]
        policy=RelayPolicy(max_entry_age=timedelta(days=1)),
    )

    assert django_delivered == fake_delivered == 0
    assert OutboxRecordModel.objects.get(pk=django_row.pk).state == OutboxState.DEAD_LETTER
    assert fake_adapter.get(fake_row.id) is not None
    assert fake_adapter.get(fake_row.id).state == OutboxState.DEAD_LETTER
