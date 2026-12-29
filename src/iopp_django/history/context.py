from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import TypeVar

from django.conf import settings
from django.db import connection
from iopp_http.history.context import get_operation_context as get_history_operation_context
from iopp_http.history.context import parse_actor
from iopp_http.observability.context import get_operation_context as get_shared_operation_context
from iopp_http.observability.context import new_correlation_id, resolve_correlation_id

from iopp_django.history.triggers import clear_history_session_context, set_history_session_context

_HISTORY_ENABLED_SETTING = "IOPP_HISTORY_ENABLED"


def history_enabled() -> bool:
    return bool(getattr(settings, _HISTORY_ENABLED_SETTING, True))


@contextmanager
def bind_history_context(
    *,
    actor: str,
    correlation_id: str | None = None,
    **related_ids: object,
) -> Iterator[None]:
    if not history_enabled():
        yield
        return

    parsed_actor = parse_actor(actor)
    resolved_correlation = correlation_id
    if resolved_correlation is None:
        shared = get_shared_operation_context()
        if shared is not None:
            resolved_correlation = shared.correlation_id
        else:
            history_scope = get_history_operation_context()
            if history_scope is not None:
                resolved_correlation = history_scope.correlation_id
            else:
                resolved_correlation = new_correlation_id()

    with connection.cursor() as cursor:
        set_history_session_context(
            cursor,
            actor=parsed_actor,
            correlation_id=resolved_correlation,
        )
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            clear_history_session_context(cursor)


_CM = TypeVar("_CM", bound=AbstractContextManager[object])


def with_history_context(
    entrypoint_wrapper: Callable[..., _CM],
    /,
    **wrapper_kwargs: object,
) -> AbstractContextManager[object]:
    """Compose an existing ``iopp_django.context`` helper with ``bind_history_context``."""

    actor = wrapper_kwargs.pop("history_actor", None)
    with_history = bool(wrapper_kwargs.pop("with_history", False))
    correlation_id = wrapper_kwargs.get("correlation_id")

    base_cm = entrypoint_wrapper(**wrapper_kwargs)

    if not with_history or not history_enabled():
        return base_cm

    resolved_actor = str(actor) if actor is not None else "system:integration"
    if correlation_id is None and "request" in wrapper_kwargs:
        request = wrapper_kwargs["request"]
        correlation_id = getattr(request, "headers", {}).get("X-Correlation-Id")

    @contextmanager
    def _composed() -> Iterator[object]:
        with base_cm as scope:
            with bind_history_context(
                actor=resolved_actor,
                correlation_id=str(correlation_id) if correlation_id is not None else None,
            ):
                yield scope

    return _composed()


def history_context_matches_observability() -> bool:
    history_context = get_history_operation_context()
    shared = get_shared_operation_context()
    if history_context is None or shared is None or shared.actor is None:
        return False
    return (
        history_context.actor == shared.actor
        and history_context.correlation_id == resolve_correlation_id()
    )