from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from iopp_http.state.inbox.store import InboxProcessingState
from tests.testapp.models import InboxRecordModel

from iopp_django.adapters import DjangoClock, DjangoInboxAdapter
from iopp_django.commands import run_inbox_worker_once


@pytest.mark.django_db(transaction=True)
def test_claim_loop_commits_before_processing_with_claimed_rows_runs_handler_outside_transaction() -> None:  # noqa: E501
    now = DjangoClock.utcnow()
    row = InboxRecordModel.objects.create(
        provider="acme",
        resource="contacts",
        correlation_id="corr-1",
        delivery_id="delivery-1",
        tolerance_deadline=now + timedelta(minutes=5),
        processing_state=InboxProcessingState.RECEIVED,
        payload_storage="inline://e30=",
    )
    adapter = DjangoInboxAdapter(InboxRecordModel)
    callbacks: list[tuple[str, ...]] = []
    processed: list[str] = []

    def processor(claimed: InboxRecordModel) -> None:
        refreshed = InboxRecordModel.objects.get(pk=claimed.pk)
        assert connection.in_atomic_block is False
        assert refreshed.processing_state == InboxProcessingState.PROCESSING
        processed.append(str(claimed.pk))

    handled = run_inbox_worker_once(
        adapter,
        limit=10,
        processor=processor,
        on_claimed=lambda row_ids: callbacks.append(row_ids),
    )

    assert handled == 1
    assert callbacks == [(str(row.pk),)]
    assert processed == [str(row.pk)]
