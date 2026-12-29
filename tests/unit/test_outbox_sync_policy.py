from __future__ import annotations

from iopp_http.policy import content_hash
from iopp_django.outbox.sync_policy import SyncStateView, is_outbound_echo, should_send_push


def test_outbox_sync_policy_when_wire_matches_last_pushed_is_echo() -> None:
    wire: dict[str, str] = {"name": "Fleet-1"}
    state = SyncStateView.from_fields(
        provider="sample",
        entity="vehicle",
        internal_id="local-1",
        last_pushed_hash=content_hash(wire),
        last_pulled_hash=None,
    )
    assert is_outbound_echo(state, wire) is True


def test_outbox_sync_policy_when_integration_actor_should_not_send() -> None:
    wire: dict[str, str] = {"name": "Fleet-1"}
    state = SyncStateView.from_fields(
        provider="sample",
        entity="vehicle",
        internal_id="local-1",
        last_pushed_hash=None,
        last_pulled_hash="other",
    )
    assert should_send_push(state, wire, "integration:sample", "sample") is False