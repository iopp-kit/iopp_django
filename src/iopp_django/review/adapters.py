from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from iopp_http.migration import CutoverSnapshot, evaluate_cutover, evaluate_rollback
from iopp_http.migration.orchestration import GateOutcome
from iopp_http.migration.parity import ParityResult
from iopp_http.migration.phases import MigrationPhase
from iopp_http.observability.redaction import RedactionPolicy, redact_event_dict

from iopp_django.review.abstract import AbstractParityRunRecord, ParityRunStatus
from iopp_django.review.messages import gate_message_for_reason

_MASKED_PLACEHOLDER = "••••"
_REDACTION_POLICY = RedactionPolicy()


@dataclass(frozen=True, slots=True)
class CutoverSnapshotInputs:
    inbox_depth: int
    outbox_depth: int
    signoff_recorded: bool
    read_source: Literal["legacy", "new"]
    rollback_window_ready: bool
    rollback_triggered: bool = False


@dataclass(frozen=True, slots=True)
class GatePanelRow:
    machine_code: str
    operator_label: str
    remediation: str
    reason: str


@dataclass(frozen=True, slots=True)
class GatePanelDisplay:
    allowed: bool
    rows: tuple[GatePanelRow, ...]
    banner: str | None


def _parity_result_from_status(status: str) -> ParityResult:
    if status == ParityRunStatus.PASS:
        return ParityResult.PASS
    if status == ParityRunStatus.WARN:
        return ParityResult.ATTENTION_NEEDED
    return ParityResult.FAIL


def build_cutover_snapshot(
    run: AbstractParityRunRecord,
    *,
    metrics: CutoverSnapshotInputs,
) -> CutoverSnapshot:
    phase = MigrationPhase(run.phase)
    return CutoverSnapshot(
        phase=phase,
        parity_result=_parity_result_from_status(run.status),
        inbox_depth=metrics.inbox_depth,
        outbox_depth=metrics.outbox_depth,
        signoff_recorded=metrics.signoff_recorded,
        read_source=metrics.read_source,
        rollback_window_ready=metrics.rollback_window_ready,
        rollback_triggered=metrics.rollback_triggered,
    )


def format_gate_outcome(
    outcome: GateOutcome,
    *,
    rollback: bool = False,
) -> GatePanelDisplay:
    message = gate_message_for_reason(outcome.reason)
    row = GatePanelRow(
        machine_code=message.machine_code,
        operator_label=message.operator_label,
        remediation=message.remediation,
        reason=outcome.reason,
    )
    if outcome.allowed:
        banner = (
            "Rollback gates passed."
            if rollback
            else "All cutover gates passed."
        )
        return GatePanelDisplay(allowed=True, rows=(), banner=banner)
    blocked_banner = (
        f"Rollback blocked: {message.operator_label}. {message.remediation}"
        if rollback
        else f"Cutover blocked: {message.operator_label}. {message.remediation}"
    )
    return GatePanelDisplay(
        allowed=False,
        rows=(row,),
        banner=blocked_banner,
    )


def evaluate_cutover_panel(
    run: AbstractParityRunRecord,
    *,
    metrics: CutoverSnapshotInputs,
) -> GatePanelDisplay:
    snapshot = build_cutover_snapshot(run, metrics=metrics)
    outcome = (
        evaluate_rollback(snapshot)
        if metrics.rollback_triggered
        else evaluate_cutover(snapshot)
    )
    return format_gate_outcome(outcome, rollback=metrics.rollback_triggered)


def format_masked_diff_column(
    value: str,
    *,
    special_category: bool,
    classification: str,
) -> str:
    if special_category:
        return _MASKED_PLACEHOLDER
    if not value:
        return "—"
    redacted = redact_event_dict(
        {"classification": classification, "diff_value": value},
        _REDACTION_POLICY,
    )
    return str(redacted.get("diff_value", _MASKED_PLACEHOLDER))


def format_threshold_summary(
    run: AbstractParityRunRecord,
) -> str:
    if not run.thresholds_json:
        return "—"
    actual_ratio = float(run.match_ratio)
    thresholds = run.thresholds_json
    min_ratio = thresholds.get("min_match_ratio")
    max_orphans = thresholds.get("max_orphan_count")
    parts: list[str] = [f"match {actual_ratio:.2%}"]
    if min_ratio is not None:
        parts.append(f"threshold ≥ {float(min_ratio):.2%}")
    parts.append(f"orphans {run.orphan_count}")
    if max_orphans is not None:
        parts.append(f"threshold ≤ {max_orphans}")
    return "; ".join(parts)


_DIFF_SEVERITY_ORDER: dict[str, int] = {
    "defect": 0,
    "orphan": 1,
    "legacy_newer": 2,
    "new_newer": 3,
    "expected_transform": 4,
}


def diff_classification_rank(classification: str) -> int:
    return _DIFF_SEVERITY_ORDER.get(classification, 99)


def diff_queryset_ordering(classification_field: str = "classification"):
    from django.db.models import Case, IntegerField, Value, When

    return Case(
        *[
            When(**{classification_field: key}, then=Value(rank))
            for key, rank in _DIFF_SEVERITY_ORDER.items()
        ],
        default=Value(99),
        output_field=IntegerField(),
    )