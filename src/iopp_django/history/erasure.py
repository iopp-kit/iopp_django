from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum

from django.db import connection
from iopp_http.history.erasure import ErasureActionKind
from iopp_http.history.models import ErasurePlan, HistoryEvent

_REDACT_TOKEN = "[redacted]"


class ErasureStepStatus(StrEnum):
    APPLIED = "applied"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class ErasureStepResult:
    step: str
    status: ErasureStepStatus
    detail: str | None = None


class DjangoErasureExecutor:
    """Apply ``ErasurePlan`` history steps at the Django database boundary."""

    def __init__(self, *, change_event_table: str = "change_event") -> None:
        self._change_event_table = change_event_table

    def execute(self, plan: ErasurePlan) -> tuple[ErasureStepResult, ...]:
        if plan.retention_override_reason:
            return (
                ErasureStepResult(
                    step="plan",
                    status=ErasureStepStatus.BLOCKED,
                    detail=plan.retention_override_reason,
                ),
            )
        results: list[ErasureStepResult] = []
        for action in plan.history_actions:
            results.append(self._apply_history_action(action))
        results.append(
            ErasureStepResult(
                step="erasure_event",
                status=ErasureStepStatus.APPLIED,
                detail=self._safe_event_summary(plan.recorded_event),
            )
        )
        return tuple(results)

    def _apply_history_action(self, action: str) -> ErasureStepResult:
        parsed = _parse_history_action(action)
        if parsed is None:
            return ErasureStepResult(
                step=action,
                status=ErasureStepStatus.SKIPPED,
                detail="unrecognized action",
            )
        if parsed.scope not in {"history", "history-context"}:
            return ErasureStepResult(
                step=action,
                status=ErasureStepStatus.SKIPPED,
                detail="non-history scope",
            )
        if parsed.action in {ErasureActionKind.REDACT, ErasureActionKind.PSEUDONYMIZE}:
            self._redact_change_event_fields(parsed.field_names)
            return ErasureStepResult(step=action, status=ErasureStepStatus.APPLIED)
        if parsed.action is ErasureActionKind.DELETE:
            self._delete_change_events(parsed.store)
            return ErasureStepResult(step=action, status=ErasureStepStatus.APPLIED)
        return ErasureStepResult(
            step=action,
            status=ErasureStepStatus.SKIPPED,
            detail=f"unsupported action {parsed.action}",
        )

    def _redact_change_event_fields(self, field_names: tuple[str, ...]) -> None:
        if not field_names:
            return
        table = self._qualified_change_event_table()
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT id, old, new FROM {table}")
            rows = cursor.fetchall()
            for row_id, old_payload, new_payload in rows:
                old_data = _load_json(old_payload)
                new_data = _load_json(new_payload)
                for field_name in field_names:
                    if field_name in old_data:
                        old_data[field_name] = _REDACT_TOKEN
                    if field_name in new_data:
                        new_data[field_name] = _REDACT_TOKEN
                old_json = _dump_json(old_data)
                new_json = _dump_json(new_data)
                if connection.vendor == "sqlite":
                    cursor.execute(
                        f'UPDATE "{self._change_event_table}" SET old = ?, new = ? WHERE id = ?',
                        [old_json, new_json, row_id],
                    )
                else:
                    cursor.execute(
                        f"UPDATE {table} SET old = %s::jsonb, new = %s::jsonb WHERE id = %s",
                        [old_json, new_json, row_id],
                    )

    def _delete_change_events(self, table_name: str) -> None:
        table = self._qualified_change_event_table()
        with connection.cursor() as cursor:
            if connection.vendor == "sqlite":
                cursor.execute(
                    f'DELETE FROM "{self._change_event_table}" WHERE table_name = ?',
                    [table_name],
                )
                return
            cursor.execute(
                f"DELETE FROM {table} WHERE table_name = %s",
                [table_name],
            )

    def _qualified_change_event_table(self) -> str:
        if connection.vendor == "postgresql":
            return f'"history"."{self._change_event_table}"'
        return f'"{self._change_event_table}"'

    @staticmethod
    def _safe_event_summary(event: HistoryEvent) -> str:
        payload = event.model_dump_json()
        for value in event.diff_summary.values() if event.diff_summary else []:
            if value not in {"none", "planned"} and len(value) > 32:
                raise ValueError("erasure event must not embed raw protected values")
        return payload


@dataclass(frozen=True)
class _ParsedHistoryAction:
    action: ErasureActionKind
    scope: str
    store: str
    field_names: tuple[str, ...]


_ACTION_RE = re.compile(
    r"^(?P<action>[a-z]+):(?P<scope>history|history-context|live)\.(?P<store>[a-z0-9_]+)"
    r"(?:\[(?P<fields>[^\]]+)\])?(?::(?P<reason>[^:].*))?$"
)


def _parse_history_action(action: str) -> _ParsedHistoryAction | None:
    match = _ACTION_RE.match(action)
    if match is None:
        return None
    try:
        parsed_action = ErasureActionKind(match.group("action"))
    except ValueError:
        return None
    fields_raw = match.group("fields")
    field_names = tuple(fields_raw.split(",")) if fields_raw else tuple()
    return _ParsedHistoryAction(
        action=parsed_action,
        scope=match.group("scope"),
        store=match.group("store"),
        field_names=field_names,
    )


def _load_json(payload: object) -> dict[str, object]:
    if payload is None:
        return {}
    if isinstance(payload, dict):
        return dict(payload)
    return json.loads(str(payload))


def _dump_json(payload: dict[str, object]) -> str:
    return json.dumps(payload)