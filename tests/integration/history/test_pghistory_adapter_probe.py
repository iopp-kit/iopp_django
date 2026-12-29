from __future__ import annotations

from iopp_http.history.adapters import DEFAULT_ADAPTER_CHOICE

from iopp_django.history.adapters import HistoryAdapterProbeOutcome, select_history_adapter


def test_default_path_prefers_generic_trigger() -> None:
    choice, outcome = select_history_adapter(prefer_rich_path=False)

    assert outcome is HistoryAdapterProbeOutcome.COMPATIBLE
    assert choice.preferred == DEFAULT_ADAPTER_CHOICE.preferred


def test_optional_pghistory_probe_documents_fork_pin_for_django_61() -> None:
    choice, outcome = select_history_adapter(
        prefer_rich_path=True,
        django_version="6.1.0",
    )

    assert choice.preferred == "fork-pinned-pgtrigger-pghistory"
    assert outcome in {
        HistoryAdapterProbeOutcome.FALLBACK_REQUIRED,
        HistoryAdapterProbeOutcome.COMPATIBLE,
    }