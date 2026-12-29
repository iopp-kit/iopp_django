from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Literal

from django.http import HttpRequest
from iopp_http.observability.context import (
    OperationContext,
    clear_operation_context,
)
from iopp_http.observability.context import (
    operation_scope as core_operation_scope,
)

from iopp_django.history.context import bind_history_context, history_enabled

Direction = Literal["pull", "receive", "push", "serve"]


def actor_from_user(user: Any) -> str:
    if getattr(user, "is_authenticated", False):
        identifier = getattr(user, "pk", None) or getattr(user, "username", None) or "unknown"
        return f"user:{identifier}"
    return "system:anonymous"


@contextmanager
def operation_scope(
    *,
    provider: str,
    direction: Direction,
    operation: str,
    resource: str | None = None,
    correlation_id: str | None = None,
    run_id: str | None = None,
    actor: str | None = None,
    related_ids: Mapping[str, object | None] | None = None,
) -> Iterator[OperationContext]:
    with core_operation_scope(
        provider=provider,
        direction=direction,
        operation=operation,
        resource=resource,
        correlation_id=correlation_id,
        run_id=run_id,
        actor=actor,
        related_ids=related_ids,
    ) as scope:
        yield scope


def bind_request_operation_context(
    request: HttpRequest,
    *,
    provider: str,
    direction: Direction,
    operation: str,
    resource: str | None = None,
    actor: str | None = None,
    related_ids: Mapping[str, object | None] | None = None,
    run_id: str | None = None,
    with_history: bool = False,
    history_actor: str | None = None,
) -> AbstractContextManager[OperationContext]:
    return _with_optional_history(
        operation_scope(
            provider=provider,
            direction=direction,
            operation=operation,
            resource=resource,
            correlation_id=request.headers.get("X-Correlation-Id"),
            run_id=run_id,
            actor=actor,
            related_ids=related_ids,
        ),
        with_history=with_history,
        history_actor=history_actor or actor or "system:anonymous",
        correlation_id=request.headers.get("X-Correlation-Id"),
    )


def bind_admin_action_context(
    request: HttpRequest,
    *,
    provider: str,
    operation: str,
    resource: str | None = None,
    related_ids: Mapping[str, object | None] | None = None,
) -> AbstractContextManager[OperationContext]:
    return bind_request_operation_context(
        request,
        provider=provider,
        direction="serve",
        operation=operation,
        resource=resource,
        actor=actor_from_user(request.user),
        related_ids=related_ids,
    )


def bind_management_command_context(
    *,
    provider: str,
    direction: Direction,
    operation: str,
    resource: str | None = None,
    correlation_id: str | None = None,
    actor: str = "system:management-command",
    related_ids: Mapping[str, object | None] | None = None,
    run_id: str | None = None,
    with_history: bool = False,
    history_actor: str | None = None,
) -> AbstractContextManager[OperationContext]:
    return _with_optional_history(
        operation_scope(
            provider=provider,
            direction=direction,
            operation=operation,
            resource=resource,
            correlation_id=correlation_id,
            run_id=run_id,
            actor=actor,
            related_ids=related_ids,
        ),
        with_history=with_history,
        history_actor=history_actor or actor,
        correlation_id=correlation_id,
    )


def _with_optional_history(
    base_cm: AbstractContextManager[OperationContext],
    *,
    with_history: bool,
    history_actor: str,
    correlation_id: str | None,
) -> AbstractContextManager[OperationContext]:
    if not with_history or not history_enabled():
        return base_cm

    @contextmanager
    def _composed() -> Iterator[OperationContext]:
        with base_cm as scope:
            with bind_history_context(
                actor=history_actor,
                correlation_id=correlation_id,
            ):
                yield scope

    return _composed()


def reset_operation_context() -> None:
    clear_operation_context()
