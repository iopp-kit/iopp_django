"""Exchange log port helpers (feature 420); Django ORM wiring stays in the host app."""

from __future__ import annotations

import logging
from typing import Protocol

from iopp_http.platform.observability.exchange_log import ExchangeLogRecord, build_safe_summary

__all__ = [
    "ExchangeLogPort",
    "ExchangeLogRecord",
    "build_safe_summary",
    "fail_open_record",
]


class ExchangeLogPort(Protocol):
    def record(self, event: ExchangeLogRecord) -> None: ...


def fail_open_record(
    port: ExchangeLogPort,
    event: ExchangeLogRecord,
    *,
    logger: logging.Logger | None = None,
) -> None:
    """Persist one exchange event; log and continue on failure (operator-safe default)."""
    log = logger or logging.getLogger("iopp_django.exchange_log")
    try:
        port.record(event)
    except Exception:  # noqa: BLE001
        log.warning(
            "exchange_log_persist_failed operation=%s",
            event.operation_id,
            exc_info=True,
        )