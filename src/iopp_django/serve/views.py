from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from iopp_http.lifecycle import ProviderManifest
from iopp_http.lifecycle.switches import LifecycleSwitchSnapshot
from iopp_http.migration.phases import MigrationPhase
from iopp_http.observability.context import get_operation_context, resolve_correlation_id
from iopp_http.serve import (
    ServeCapability,
    ServeCursor,
    ServedReadOutcome,
    ServeRequestScope,
    evaluate_serve_cursor,
    evaluate_serve_direction,
    served_read_outcome_from_gating,
)

from iopp_django.context import bind_request_operation_context
from iopp_django.serve.protocols import (
    ServeAuthError,
    ServeAuthHook,
    ServeRateBudgetHook,
    ServeReadCallback,
)
from iopp_django.serve.responses import (
    decode_continuation_token,
    serve_outcome_to_http_response,
)

_SCOPE_QUERY_FIELDS = (
    "audience",
    "tenant_boundary",
    "resource_filter",
    "field_set_name",
    "auth_context_ref",
    "max_window",
)


@dataclass(frozen=True, slots=True)
class ServeViewSettings:
    capability: ServeCapability
    auth_hook: ServeAuthHook
    read_callback: ServeReadCallback
    manifest: ProviderManifest
    rate_budget_hook: ServeRateBudgetHook | None = None
    switches: LifecycleSwitchSnapshot | None = None
    migration_phase: MigrationPhase | None = None
    max_page_items: int | None = None
    with_history: bool = False


def _parse_request_scope(
    request: HttpRequest, policy: ServeRequestScope
) -> ServeRequestScope | None:
    values: dict[str, str | None] = {}
    for field in _SCOPE_QUERY_FIELDS:
        raw = request.GET.get(field)
        if raw is None or raw == "":
            values[field] = getattr(policy, field)
        else:
            values[field] = raw.strip()
    required = (
        values["audience"],
        values["tenant_boundary"],
        values["field_set_name"],
        values["auth_context_ref"],
    )
    if not all(required):
        return None
    return ServeRequestScope(
        audience=values["audience"] or "",
        tenant_boundary=values["tenant_boundary"] or "",
        resource_filter=values["resource_filter"],
        field_set_name=values["field_set_name"] or "",
        auth_context_ref=values["auth_context_ref"] or "",
        max_window=values["max_window"],
    )


def _continuation_token_from_request(request: HttpRequest) -> str | None:
    header = request.headers.get("X-Continuation-Token")
    if header:
        return header.strip()
    query = request.GET.get("cursor")
    if query:
        return query.strip()
    return None


def _invalid_cursor_outcome(correlation_ref: str, reason: str) -> ServedReadOutcome:
    return ServedReadOutcome(
        status="invalid_cursor",
        records_returned=0,
        block_reason=reason,
        correlation_ref=correlation_ref,
    )


def _cursor_from_request(
    request: HttpRequest,
    *,
    correlation_ref: str,
) -> tuple[ServeCursor | None, ServedReadOutcome | None]:
    token = _continuation_token_from_request(request)
    if token is None:
        return None, None
    decoded = decode_continuation_token(token)
    if decoded is None:
        return None, _invalid_cursor_outcome(correlation_ref, "malformed_continuation_token")
    return decoded, None


def _merge_outcome_cursors(
    callback_outcome: ServedReadOutcome,
    cursor_outcome: ServedReadOutcome,
) -> ServedReadOutcome:
    if callback_outcome.status != "served":
        return callback_outcome
    if callback_outcome.next_cursor is not None:
        return callback_outcome
    if cursor_outcome.next_cursor is None:
        return callback_outcome
    return callback_outcome.model_copy(update={"next_cursor": cursor_outcome.next_cursor})


def _apply_max_page_items(outcome: ServedReadOutcome, cap: int | None) -> ServedReadOutcome:
    if cap is None or outcome.records_returned <= cap:
        return outcome
    return outcome.model_copy(update={"records_returned": cap})


def create_django_serve_view(*, settings: ServeViewSettings) -> Any:
    capability = settings.capability
    provider = capability.provider
    resource = capability.resource_name
    switches = (
        settings.switches if settings.switches is not None else LifecycleSwitchSnapshot()
    )

    @csrf_exempt
    def view(request: HttpRequest) -> HttpResponse:
        if request.method not in {"GET", "HEAD"}:
            return JsonResponse({"error": "method_not_allowed"}, status=405)

        try:
            settings.auth_hook(request)
        except ServeAuthError as error:
            return JsonResponse({"error": str(error)}, status=error.status_code)

        correlation_ref = resolve_correlation_id(request.headers.get("X-Correlation-Id"))

        with bind_request_operation_context(
            request,
            provider=provider,
            direction="serve",
            operation="serve.poll",
            resource=resource,
            with_history=settings.with_history,
        ):
            scope = _parse_request_scope(request, capability.scope_policy)
            if scope is None:
                outcome = _invalid_cursor_outcome(correlation_ref, "incomplete_request_scope")
                return serve_outcome_to_http_response(
                    outcome,
                    provider=provider,
                    resource=resource,
                )

            parsed_cursor, malformed_outcome = _cursor_from_request(
                request,
                correlation_ref=correlation_ref,
            )
            if malformed_outcome is not None:
                return serve_outcome_to_http_response(
                    malformed_outcome,
                    provider=provider,
                    resource=resource,
                )

            cursor_outcome = evaluate_serve_cursor(
                capability=capability,
                cursor=parsed_cursor,
                requested_scope=scope,
                correlation_ref=correlation_ref,
            )
            if cursor_outcome.status in {"invalid_cursor", "complete"}:
                return serve_outcome_to_http_response(
                    cursor_outcome,
                    provider=provider,
                    resource=resource,
                )

            operation_context = get_operation_context()
            if operation_context is None:
                raise RuntimeError("operation context missing after bind_request_operation_context")

            throttled = (
                settings.rate_budget_hook(request, capability=capability)
                if settings.rate_budget_hook is not None
                else False
            )
            policy = evaluate_serve_direction(
                capability=capability,
                request_scope=scope,
                operation_context=operation_context,
                manifest=settings.manifest,
                switches=switches,
                migration_phase=settings.migration_phase,
                throttled=throttled,
            )
            gating_outcome = served_read_outcome_from_gating(
                policy,
                correlation_ref=correlation_ref,
                throttled=throttled,
            )
            if gating_outcome is not None:
                return serve_outcome_to_http_response(
                    gating_outcome,
                    provider=provider,
                    resource=resource,
                )

            callback_outcome = settings.read_callback(
                request,
                scope=scope,
                cursor=parsed_cursor,
                correlation_ref=correlation_ref,
            )
            outcome = _merge_outcome_cursors(callback_outcome, cursor_outcome)
            outcome = _apply_max_page_items(outcome, settings.max_page_items)
            return serve_outcome_to_http_response(
                outcome,
                provider=provider,
                resource=resource,
            )

    return view