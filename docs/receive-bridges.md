# Django alternate receive bridges

HTTP entrypoints in `iopp_django` for **017** alternate receive channels. Webhook intake stays in
[`binding.md`](binding.md) (`create_django_receive_view`). File-drop multipart uploads
use `iopp_django.receive_channels`.

## File-drop upload view

```python
from iopp_http.lifecycle import Direction, Lifecycle, ProviderManifest

from iopp_django import DjangoInboxAdapter, create_django_file_drop_receive_view

inbox_adapter = DjangoInboxAdapter(InboxRecordModel)
manifest = ProviderManifest(
    provider_name="acme",
    lifecycle=Lifecycle.PERMANENT,
    directions=frozenset({Direction.RECEIVE}),
)

file_drop_view = create_django_file_drop_receive_view(
    "acme",
    inbox_adapter,
    authenticity=my_upload_authenticity,
    store_payload=my_payload_storage,
    manifest=manifest,
    max_upload_bytes=10 * 1024 * 1024,
)
```

Register alongside the webhook bridge in URLconf:

```python
from django.urls import path

urlpatterns = [
    path("webhooks/acme/", receive_view),
    path("integrations/acme/file-drops/", file_drop_view),
]
```

### Multipart form fields

| Field | Required | Notes |
| --- | --- | --- |
| `drop_id` | yes | Logical drop or upload session id |
| `integrity_check` | yes | `checksum`, `signed_manifest`, or `trusted_path` |
| `manifest_ref` | optional | Manifest location when using signed manifests |
| `integrity_value` | optional | Expected checksum or signature reference |
| `byte_size_hint` | optional | Diagnostic size hint |
| `payload` | yes | Uploaded file part |

### Delivery identifier (dedupe)

`delivery_id` follows **017** rules:
`{provider}:file_drop:{drop_id}:{manifest_ref_or_no-manifest}`. Retries with the same descriptor
dedupe like webhook receive (`PutStatus.DUPLICATE`).

### Gating outcomes

Before payload storage or inbox put, the view evaluates **010** receive direction gating via **017**
`evaluate_receive_direction`. When blocked:

- HTTP `403` with `{"status": "blocked", "reason": "<direction_blocked:...>"}`.
- No inbox row and no call to `store_payload`.

When integrity validation fails:

- HTTP `400` with `{"error": "integrity_failure", "reason": "<017 reason>"}`.
- No inbox row.

### Logging and operation context

Each request binds **007** context through `bind_request_operation_context`:

- `direction=receive`
- `operation=file_drop.upload`
- `related_ids.mechanism=file_drop`
- `resource` defaults to `file_drop` (overridable factory argument)

Structured logs MUST include provider, direction, mechanism, `delivery_id`, inbox row id, and
`correlation_id` only. Do not log uploaded bytes, checksum secrets, or raw multipart bodies.

## Stream intake (worker only)

Stream receive has **no** Django HTTP view. Bind context in a management command or worker loop and
call **017** stream helpers (`prepare_stream_intake`, `put_intake_envelope`) the same way non-Django
consumers do. See [receive-channels.md](../iopp/docs/l4-services/receive-channels.md).

Example worker sketch:

```python
from iopp_django import bind_management_command_context, run_management_command

run_management_command(
    provider="acme",
    direction="receive",
    operation="stream.consume",
    resource="orders",
    callback=lambda: consume_partition_once(bus, inbox_store),
)
```

## Validation

Integration tests live under `packages/iopp_django/tests/integration/receive_channels/`. Quickstart:
[`specs/019-django-alternate-receive-bridges/quickstart.md`](../../../specs/019-django-alternate-receive-bridges/quickstart.md).