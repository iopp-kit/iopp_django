from __future__ import annotations

from decimal import Decimal

import pytest
from iopp_http.migration.orchestration import GateName
from tests.testapp.models import ParityRunRecord

from iopp_django.review.adapters import CutoverSnapshotInputs, evaluate_cutover_panel


@pytest.mark.django_db
def test_gate_panel_maps_failed_parity_gate_from_evaluator() -> None:
    run = ParityRunRecord.objects.create(
        provider="acme",
        entity_set="contacts",
        phase="parity_gate",
        status="fail",
        match_ratio=Decimal("0.5000"),
        orphan_count=12,
    )
    panel = evaluate_cutover_panel(
        run,
        metrics=CutoverSnapshotInputs(
            inbox_depth=0,
            outbox_depth=0,
            signoff_recorded=True,
            read_source="legacy",
            rollback_window_ready=True,
        ),
    )

    assert panel.allowed is False
    assert len(panel.rows) == 1
    assert panel.rows[0].machine_code == GateName.PARITY.value
    assert panel.rows[0].operator_label == "Parity evidence"
    assert "parity" in panel.rows[0].remediation.lower()