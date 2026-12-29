from __future__ import annotations

from collections.abc import Callable
from typing import Any

from iopp_http.state.outbox import RelayPolicy, run_relay_once
from iopp_http.state.outbox.relay import PushExecutor

from iopp_django.context import Direction, bind_management_command_context


def run_inbox_worker_once(
    adapter: Any,
    *,
    limit: int,
    processor: Callable[[Any], None],
    on_claimed: Callable[[tuple[str, ...]], None] | None = None,
) -> int:
    claimed_rows = adapter.claim_for_processing(limit, on_commit=on_claimed)
    for row in claimed_rows:
        processor(row)
    return len(claimed_rows)


def run_outbox_worker_once(
    adapter: Any,
    *,
    executor: PushExecutor,
    policy: RelayPolicy = RelayPolicy(),
) -> int:
    return run_relay_once(executor, store=adapter, policy=policy)  # type: ignore[arg-type]


def run_management_command(
    *,
    provider: str,
    direction: Direction,
    operation: str,
    callback: Callable[[], int],
    resource: str | None = None,
    correlation_id: str | None = None,
    run_id: str | None = None,
    actor: str = "system:management-command",
) -> int:
    with bind_management_command_context(
        provider=provider,
        direction=direction,
        operation=operation,
        resource=resource,
        correlation_id=correlation_id,
        run_id=run_id,
        actor=actor,
    ):
        return callback()
