from __future__ import annotations

import importlib.util
from enum import StrEnum

from django import get_version
from iopp_http.history.adapters import DEFAULT_ADAPTER_CHOICE
from iopp_http.history.models import AdapterChoice


class HistoryAdapterProbeOutcome(StrEnum):
    COMPATIBLE = "compatible"
    FALLBACK_REQUIRED = "fallback_required"
    UNSUPPORTED = "unsupported"


def select_history_adapter(
    *,
    prefer_rich_path: bool = False,
    django_version: str | None = None,
) -> tuple[AdapterChoice, HistoryAdapterProbeOutcome]:
    """Typed adapter ladder facade mirroring **013** default vs optional pghistory path."""

    version = django_version or get_version()
    if not prefer_rich_path:
        return DEFAULT_ADAPTER_CHOICE, HistoryAdapterProbeOutcome.COMPATIBLE

    rich_choice = AdapterChoice(
        preferred="fork-pinned-pgtrigger-pghistory",
        compatibility_gate=DEFAULT_ADAPTER_CHOICE.compatibility_gate,
        fallback_order=DEFAULT_ADAPTER_CHOICE.fallback_order,
    )
    if importlib.util.find_spec("pghistory") is None:
        return rich_choice, HistoryAdapterProbeOutcome.FALLBACK_REQUIRED

    major_minor = tuple(int(part) for part in version.split(".")[:2])
    if major_minor >= (6, 1):
        return rich_choice, HistoryAdapterProbeOutcome.FALLBACK_REQUIRED
    return rich_choice, HistoryAdapterProbeOutcome.COMPATIBLE