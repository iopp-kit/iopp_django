"""Sync-state view and outbound push/echo helpers for host outbox relays."""

from __future__ import annotations

from dataclasses import dataclass

from iopp_http.policy import is_echo, should_push


@dataclass(frozen=True, slots=True)
class SyncStateView:
    provider: str
    entity: str
    internal_id: str
    last_pushed_hash: str | None
    last_pulled_hash: str | None
    last_change_actor: str | None

    @classmethod
    def from_fields(
        cls,
        *,
        provider: str,
        entity: str,
        internal_id: str,
        last_pushed_hash: str | None,
        last_pulled_hash: str | None,
        last_change_actor: str | None = None,
    ) -> SyncStateView:
        return cls(
            provider=provider,
            entity=entity,
            internal_id=internal_id,
            last_pushed_hash=last_pushed_hash,
            last_pulled_hash=last_pulled_hash,
            last_change_actor=last_change_actor,
        )


def is_outbound_echo(sync_state: SyncStateView | None, wire_payload: object) -> bool:
    return is_echo(sync_state, wire_payload)


def should_send_push(
    sync_state: SyncStateView | None,
    wire_payload: object,
    change_actor: str | None,
    provider: str,
) -> bool:
    return should_push(sync_state, wire_payload, change_actor, provider)


__all__ = [
    "SyncStateView",
    "is_outbound_echo",
    "should_send_push",
]