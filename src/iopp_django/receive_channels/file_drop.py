from __future__ import annotations

import hashlib
from typing import Any

from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from iopp_http.lifecycle import ProviderManifest
from iopp_http.lifecycle.switches import LifecycleSwitchSnapshot
from iopp_http.observability.context import resolve_correlation_id
from iopp_http.receive.channels import (
    FileDropDescriptor,
    FileDropIntegrityFailure,
    IntakePutAccepted,
    IntakePutBlocked,
    build_file_drop_envelope,
    envelope_with_gating,
    evaluate_receive_direction,
    put_intake_envelope,
    validate_file_drop_descriptor,
)
from iopp_http.state.inbox.store import PutStatus

from iopp_django.context import bind_request_operation_context
from iopp_django.receive import ReceiveInbox
from iopp_django.receive_channels.protocols import (
    PayloadStorageHook,
    UploadAuthenticityError,
    UploadAuthenticityHook,
)

_PAYLOAD_FIELD = "payload"


class _InboxIntakePort:
    """Maps **017** put_intake_envelope onto the **014** inbox adapter protocol."""

    def __init__(self, inbox: ReceiveInbox, *, resource: str | None) -> None:
        self._inbox = inbox
        self._resource = resource

    def put_if_new(
        self,
        provider: str,
        delivery_id: str,
        body: bytes,
        *,
        correlation_id: str | None = None,
        receive_mechanism: str | None = None,
        intake_metadata: dict[str, str] | None = None,
    ) -> Any:
        del receive_mechanism, intake_metadata
        return self._inbox.put_if_new(
            provider,
            delivery_id,
            body,
            correlation_id=correlation_id,
            resource=self._resource,
        )

    def enqueue_processing(self, row_id: str) -> None:
        self._inbox.enqueue_processing(row_id)


def _parse_content_length(request: HttpRequest) -> int | None:
    raw = request.META.get("CONTENT_LENGTH")
    if raw in (None, ""):
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _parse_descriptor(request: HttpRequest) -> FileDropDescriptor | JsonResponse:
    drop_id = request.POST.get("drop_id", "").strip()
    integrity_check = request.POST.get("integrity_check", "").strip()
    if not drop_id or integrity_check not in {"checksum", "signed_manifest", "trusted_path"}:
        return JsonResponse({"error": "invalid_descriptor"}, status=400)

    manifest_ref = request.POST.get("manifest_ref")
    manifest_ref = manifest_ref.strip() if manifest_ref else None
    integrity_value = request.POST.get("integrity_value")
    integrity_value = integrity_value.strip() if integrity_value else None
    byte_size_hint_raw = request.POST.get("byte_size_hint")
    byte_size_hint: int | None = None
    if byte_size_hint_raw:
        try:
            byte_size_hint = int(byte_size_hint_raw)
        except ValueError:
            return JsonResponse({"error": "invalid_byte_size_hint"}, status=400)

    return FileDropDescriptor(
        drop_id=drop_id,
        manifest_ref=manifest_ref,
        integrity_check=integrity_check,  # type: ignore[arg-type]
        integrity_value=integrity_value,
        byte_size_hint=byte_size_hint,
    )


def _checksum_for_payload(payload_bytes: bytes) -> str:
    digest = hashlib.sha256(payload_bytes).hexdigest()
    return f"sha256:{digest}"


def create_django_file_drop_receive_view(
    provider: str,
    inbox: ReceiveInbox,
    *,
    authenticity: UploadAuthenticityHook,
    store_payload: PayloadStorageHook,
    manifest: ProviderManifest,
    max_upload_bytes: int,
    resource: str = "file_drop",
    switches: LifecycleSwitchSnapshot | None = None,
) -> Any:
    snapshot = switches if switches is not None else LifecycleSwitchSnapshot()
    intake_port = _InboxIntakePort(inbox, resource=resource)

    @csrf_exempt
    def view(request: HttpRequest) -> JsonResponse:
        if request.method != "POST":
            return JsonResponse({"error": "method_not_allowed"}, status=405)

        content_type = request.content_type or ""
        if "multipart/form-data" not in content_type:
            return JsonResponse({"error": "multipart_required"}, status=415)

        content_length = _parse_content_length(request)
        if content_length is not None and content_length > max_upload_bytes:
            return JsonResponse({"error": "payload_too_large"}, status=413)

        descriptor_or_error = _parse_descriptor(request)
        if isinstance(descriptor_or_error, JsonResponse):
            return descriptor_or_error
        descriptor = descriptor_or_error

        upload = request.FILES.get(_PAYLOAD_FIELD)
        if upload is None:
            return JsonResponse({"error": "missing_payload"}, status=400)

        payload_bytes = upload.read()
        if len(payload_bytes) > max_upload_bytes:
            return JsonResponse({"error": "payload_too_large"}, status=413)

        correlation_id = resolve_correlation_id(request.headers.get("X-Correlation-Id"))

        with bind_request_operation_context(
            request,
            provider=provider,
            direction="receive",
            operation="file_drop.upload",
            resource=resource,
            related_ids={"mechanism": "file_drop"},
        ):
            try:
                authenticity.verify(request, descriptor)
            except UploadAuthenticityError as error:
                return JsonResponse({"error": str(error)}, status=error.status_code)

            gating = evaluate_receive_direction(manifest, snapshot)
            if not gating.allowed:
                return JsonResponse(
                    {
                        "status": "blocked",
                        "reason": gating.blocked_reason,
                    },
                    status=403,
                )

            computed_checksum = (
                _checksum_for_payload(payload_bytes)
                if descriptor.integrity_check == "checksum"
                else None
            )
            validated = validate_file_drop_descriptor(
                descriptor,
                computed_checksum=computed_checksum,
            )
            if isinstance(validated, FileDropIntegrityFailure):
                return JsonResponse(
                    {"error": "integrity_failure", "reason": validated.reason},
                    status=400,
                )

            upload.seek(0)
            payload_ref = store_payload.store(request, descriptor, upload)
            envelope = envelope_with_gating(
                build_file_drop_envelope(
                    provider=provider,
                    descriptor=validated,
                    correlation_ref=correlation_id,
                    payload_ref=payload_ref,
                ),
                gating,
            )
            put_outcome = put_intake_envelope(
                intake_port,
                envelope,
                body=payload_bytes,
            )
            if isinstance(put_outcome, IntakePutBlocked):
                return JsonResponse(
                    {
                        "status": "blocked",
                        "reason": put_outcome.outcome.blocked_reason,
                    },
                    status=403,
                )
            assert isinstance(put_outcome, IntakePutAccepted)
            put_result = put_outcome.put_result
            if put_result.status is PutStatus.CREATED and put_result.row_id is not None:
                inbox.enqueue_processing(put_result.row_id)

        return JsonResponse(
            {
                "status": "accepted",
                "delivery_id": envelope.delivery_id,
            },
            status=202,
        )

    return view