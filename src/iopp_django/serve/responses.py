from __future__ import annotations

import base64
import json
import logging

from django.http import HttpResponse, JsonResponse
from iopp_http.serve.contracts import ServeCursor, ServedReadOutcome

_logger = logging.getLogger(__name__)

_BLOCKED_HTTP_STATUS = 403
_THROTTLED_HTTP_STATUS = 429
_INVALID_CURSOR_HTTP_STATUS = 400
_SERVED_HTTP_STATUS = 200
_COMPLETE_HTTP_STATUS = 200


def encode_continuation_token(cursor: ServeCursor) -> str:
    payload = json.dumps(cursor.model_dump(mode="json"), separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")


def decode_continuation_token(token: str) -> ServeCursor | None:
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        return ServeCursor.model_validate_json(raw)
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def _log_outcome(outcome: ServedReadOutcome, *, provider: str, resource: str) -> None:
    _logger.info(
        "serve_outcome",
        extra={
            "serve_status": outcome.status,
            "provider": provider,
            "resource": resource,
            "correlation_ref": outcome.correlation_ref,
            "records_returned": outcome.records_returned,
            "block_reason": outcome.block_reason,
        },
    )


def serve_outcome_to_http_response(
    outcome: ServedReadOutcome,
    *,
    provider: str,
    resource: str,
) -> HttpResponse:
    _log_outcome(outcome, provider=provider, resource=resource)

    body: dict[str, object] = {
        "status": outcome.status,
        "records_returned": outcome.records_returned,
        "correlation_ref": outcome.correlation_ref,
    }
    if outcome.block_reason is not None:
        body["block_reason"] = outcome.block_reason

    if outcome.status == "served":
        if outcome.next_cursor is not None:
            body["continuation_token"] = encode_continuation_token(outcome.next_cursor)
        return JsonResponse(body, status=_SERVED_HTTP_STATUS)

    if outcome.status == "complete":
        return JsonResponse(body, status=_COMPLETE_HTTP_STATUS)

    if outcome.status == "invalid_cursor":
        return JsonResponse(body, status=_INVALID_CURSOR_HTTP_STATUS)

    if outcome.status == "blocked_direction":
        return JsonResponse(body, status=_BLOCKED_HTTP_STATUS)

    if outcome.status == "throttled":
        response = JsonResponse(body, status=_THROTTLED_HTTP_STATUS)
        response["Retry-After"] = "60"
        return response

    raise ValueError(f"unsupported serve outcome status: {outcome.status!r}")