from __future__ import annotations

from iopp_http.platform.observability.exchange_log import ExchangeLogRecord
from iopp_django.exchange_log import build_safe_summary, fail_open_record


def test_exchange_log_redaction_when_secrets_not_in_allowed_keys() -> None:
    allowed = frozenset({"http_status"})
    raw = {"http_status": 401, "password": "x", "patient_name": "synthetic"}
    assert build_safe_summary(raw, allowed) == {"http_status": 401}


def test_fail_open_record_when_port_raises_does_not_propagate() -> None:
    class BrokenPort:
        def record(self, event: ExchangeLogRecord) -> None:
            raise RuntimeError("db down")

    event = ExchangeLogRecord(
        integration_id="sample",
        direction="push",
        operation_id="POST /items",
        outcome="failed",
    )
    fail_open_record(BrokenPort(), event)