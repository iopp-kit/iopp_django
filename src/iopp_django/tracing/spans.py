from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Literal

DirectionLiteral = Literal["pull", "receive", "push", "serve"]


@contextlib.contextmanager
def entrypoint_span(
    *,
    provider: str,
    direction: DirectionLiteral,
    operation: str,
    resource: str | None = None,
    run_id: str | None = None,
    mechanism: str | None = None,
    enabled: bool,
) -> Iterator[None]:
    """Open a non-HTTP entrypoint span; no-op when disabled or OTEL is missing."""
    if not enabled:
        yield
        return
    try:
        from opentelemetry import trace
    except ImportError:
        yield
        return
    attributes: dict[str, str] = {
        "provider": provider,
        "direction": direction,
        "operation": operation,
    }
    if resource is not None:
        attributes["resource"] = resource
    if run_id is not None:
        attributes["run_id"] = run_id
    if mechanism is not None:
        attributes["mechanism"] = mechanism
    tracer = trace.get_tracer("iopp_django.tracing")
    with tracer.start_as_current_span("iopp.entrypoint", attributes=attributes):
        yield