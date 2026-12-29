from __future__ import annotations

import pytest
from iopp_http.history.context import get_operation_context
from iopp_http.observability.context import resolve_correlation_id
from tests.testapp.models import HistoryTrackedModel

from iopp_django.context import bind_management_command_context, bind_request_operation_context
from iopp_django.history.context import history_context_matches_observability


@pytest.mark.django_db
def test_management_command_history_context_matches_observability(history_events) -> None:
    with bind_management_command_context(
        provider="acme",
        direction="pull",
        operation="contacts.sync",
        resource="contacts",
        correlation_id="corr-mgmt-history",
        actor="system:management-command",
        with_history=True,
        history_actor="system:management-command",
    ):
        assert history_context_matches_observability()
        history_scope = get_operation_context()
        assert history_scope is not None
        assert history_scope.correlation_id == resolve_correlation_id()
        HistoryTrackedModel.objects.create(name="context-bound")

    events = history_events(table_name=HistoryTrackedModel._meta.db_table)
    assert events
    assert events[-1]["correlation_id"] == "corr-mgmt-history"
    assert events[-1]["actor"] == "system:management-command"


@pytest.mark.django_db
def test_receive_wrapper_history_context_matches_observability(rf, history_events) -> None:
    request = rf.post("/hooks/acme", headers={"X-Correlation-Id": "corr-receive-77"})
    with bind_request_operation_context(
        request,
        provider="acme",
        direction="receive",
        operation="webhook.ingest",
        resource="contacts",
        actor="integration:acme",
        with_history=True,
        history_actor="integration:acme",
    ):
        assert history_context_matches_observability()
        HistoryTrackedModel.objects.create(name="receive-bound")

    events = history_events(table_name=HistoryTrackedModel._meta.db_table)
    assert events[-1]["correlation_id"] == "corr-receive-77"
    assert events[-1]["actor"] == "integration:acme"