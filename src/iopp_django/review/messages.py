from __future__ import annotations

from dataclasses import dataclass

from iopp_http.migration.orchestration import GateName

EMPTY_PARITY_RUNS_MESSAGE = (
    "No parity runs yet. Run the parity command documented in "
    "packages/iopp_http/docs/domain/migration-cutover.md and operator-review.md."
)
EMPTY_SYNC_CONFLICTS_MESSAGE = (
    "No sync conflicts recorded. Open conflicts appear when ownership policy "
    "detects a manual merge during parallel run."
)

STALE_PARITY_BANNER_TEMPLATE = "Evidence may be stale for current phase {phase}."


@dataclass(frozen=True, slots=True)
class GateMessage:
    machine_code: str
    operator_label: str
    remediation: str


_GATE_CATALOG: dict[str, GateMessage] = {
    "cutover_requires_parity_gate_phase": GateMessage(
        machine_code=GateName.PHASE.value,
        operator_label="Lifecycle phase",
        remediation="Advance the integration to the parity_gate phase before cutover.",
    ),
    "cutover_requires_passing_parity_result": GateMessage(
        machine_code=GateName.PARITY.value,
        operator_label="Parity evidence",
        remediation="Re-run parity until match ratio and orphan counts meet thresholds.",
    ),
    "cutover_requires_drained_inbox_and_outbox": GateMessage(
        machine_code=GateName.QUEUE_DRAIN.value,
        operator_label="Queue drain",
        remediation="Drain inbox and outbox queues for this provider before cutover.",
    ),
    "cutover_requires_recorded_signoff": GateMessage(
        machine_code=GateName.SIGNOFF.value,
        operator_label="Migration sign-off",
        remediation="Record migration sign-off in application workflow before cutover.",
    ),
    "cutover_requires_replayable_rollback_window": GateMessage(
        machine_code=GateName.ROLLBACK_WINDOW.value,
        operator_label="Rollback window",
        remediation="Ensure rollback replay window is ready and documented.",
    ),
    "cutover_requires_legacy_read_source_before_flip": GateMessage(
        machine_code=GateName.READ_SOURCE.value,
        operator_label="Read source",
        remediation="Keep legacy read routing until cutover gates pass.",
    ),
    "cutover_ready": GateMessage(
        machine_code=GateName.PARITY.value,
        operator_label="Cutover ready",
        remediation="All cutover gates passed; follow application cutover runbook.",
    ),
    "rollback_not_requested": GateMessage(
        machine_code=GateName.ROLLBACK_TRIGGER.value,
        operator_label="Rollback trigger",
        remediation="Request rollback through application controls before evaluating gates.",
    ),
    "rollback_requires_rollback_window_phase": GateMessage(
        machine_code=GateName.PHASE.value,
        operator_label="Rollback phase",
        remediation="Move the integration into rollback_window before executing rollback.",
    ),
    "rollback_requires_legacy_read_source": GateMessage(
        machine_code=GateName.READ_SOURCE.value,
        operator_label="Read source",
        remediation="Rollback requires legacy read routing.",
    ),
    "rollback_requires_replayable_delta_window": GateMessage(
        machine_code=GateName.ROLLBACK_WINDOW.value,
        operator_label="Rollback window",
        remediation="Prepare a replayable delta window before rollback.",
    ),
    "rollback_ready": GateMessage(
        machine_code=GateName.ROLLBACK_TRIGGER.value,
        operator_label="Rollback ready",
        remediation="Rollback gates passed; follow application rollback runbook.",
    ),
}


def gate_message_for_reason(reason: str) -> GateMessage:
    known = _GATE_CATALOG.get(reason)
    if known is not None:
        return known
    return GateMessage(
        machine_code="unknown",
        operator_label="Cutover gate",
        remediation="Review migration-cutover documentation for this gate reason.",
    )


RESOLVE_CONFIRM_MESSAGE = (
    "This will enqueue an apply update via your app's resolver hook."
)
ECHO_DISMISS_CONFIRM_MESSAGE = (
    "Use only when sync-state shows an echo; business data will not change."
)

PERMISSION_VIEW_PARITY = "view_<model>"  # documented pattern; apps substitute concrete model name
PERMISSION_VIEW_CONFLICTS = "view_<model>"
PERMISSION_RESOLVE_CONFLICTS = "resolve_sync_conflict"