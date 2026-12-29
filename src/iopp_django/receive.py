from __future__ import annotations

from typing import Any, Protocol

from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from iopp_http.observability.context import resolve_correlation_id
from iopp_http.receive.verify import SignatureVerifier, VerificationError
from iopp_http.state.inbox.store import PutResult, PutStatus

from iopp_django.context import bind_request_operation_context


class ReceiveInbox(Protocol):
    def put_if_new(
        self,
        provider: str,
        delivery_id: str,
        body: bytes,
        *,
        correlation_id: str | None = None,
        resource: str | None = None,
    ) -> PutResult: ...

    def enqueue_processing(self, row_id: str) -> None: ...


def create_django_receive_view(
    provider: str,
    verifier: SignatureVerifier,
    inbox: ReceiveInbox,
    *,
    resource: str = "inbox",
) -> Any:
    @csrf_exempt
    def view(request: HttpRequest) -> JsonResponse:
        body = request.body
        headers = {key.lower(): value for key, value in request.headers.items()}
        try:
            verifier.verify(headers, body)
        except VerificationError as error:
            return JsonResponse({"error": str(error)}, status=error.status_code)

        delivery_id = headers.get("x-delivery-id")
        if not delivery_id:
            return JsonResponse({"error": "Missing delivery id"}, status=400)

        correlation_id = resolve_correlation_id(headers.get("x-correlation-id"))
        with bind_request_operation_context(
            request,
            provider=provider,
            direction="receive",
            operation="webhook.delivered",
            resource=resource,
        ):
            put_result = inbox.put_if_new(
                provider,
                delivery_id,
                body,
                correlation_id=correlation_id,
                resource=resource,
            )
            if put_result.status is PutStatus.CREATED and put_result.row_id is not None:
                inbox.enqueue_processing(put_result.row_id)
        return JsonResponse({"status": "accepted"}, status=202)

    return view
