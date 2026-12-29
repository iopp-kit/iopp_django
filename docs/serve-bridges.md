# Django outbound serve bridges

HTTP entrypoints in `iopp_django` for **016** outbound serve (provider-initiated reads). Webhook
receive stays in [`binding.md`](binding.md); file-drop uploads use
[`receive-bridges.md`](receive-bridges.md).

## Serve poll view

```python
from iopp_http.lifecycle import Direction, Lifecycle, ProviderManifest
from iopp_http.serve import (
    ServeContinuationPolicy,
    ServeDirectionPolicy,
    ServeRequestScope,
    define_serve_capability,
)

from iopp_django import ServeViewSettings, create_django_serve_view

scope_policy = ServeRequestScope(
    audience="partner",
    tenant_boundary="t1",
    field_set_name="events",
    auth_context_ref="cred",
)
capability = define_serve_capability(
    provider="acme",
    lifecycle="permanent",
    resource_name="events",
    scope_policy=scope_policy,
    continuation_policy=ServeContinuationPolicy(
        mode="paginated_feed",
        supports_continuation=True,
        supports_restart=True,
        invalid_cursor_outcome="restart_required",
    ),
    gating_policy=ServeDirectionPolicy(
        lifecycle_kind="permanent",
        direction_enabled=True,
        read_source="n/a",
        scope_allowed=True,
    ),
)
manifest = ProviderManifest(
    provider_name="acme",
    lifecycle=Lifecycle.PERMANENT,
    directions=frozenset({Direction.SERVE, Direction.RECEIVE}),
)

serve_view = create_django_serve_view(
    settings=ServeViewSettings(
        capability=capability,
        auth_hook=my_serve_auth_hook,
        read_callback=my_serve_read_callback,
        manifest=manifest,
        rate_budget_hook=my_optional_rate_budget_hook,
    )
)
```

Each request binds **014** / **007** operation context with `direction=serve` before **016**
cursor validation and lifecycle gating run.

### Receive and serve URLconf together

```python
from django.urls import path

urlpatterns = [
    path("webhooks/acme/", receive_view),
    path("integrations/acme/file-drops/", file_drop_view),
    path("integrations/acme/events/", serve_view),
]
```

Receive and serve routes share `bind_request_operation_context` (and optional **022** history
nesting via `ServeViewSettings.with_history=True`) without importing provider packages in the
binding.

### Query parameters and continuation

| Input | Source | Notes |
| --- | --- | --- |
| Scope fields | Query string | Defaults to `capability.scope_policy` when omitted |
| `cursor` | Query string | Opaque continuation token from a prior response |
| `X-Continuation-Token` | Header | Alternative to `cursor` query parameter |
| `X-Correlation-Id` | Header | Propagates into serve outcomes and logs |

Continuation tokens are base64url-encoded **016** `ServeCursor` payloads. Application read
callbacks own record materialization; the binding validates cursors and maps outcomes to HTTP.

### Gating and HTTP status mapping

| Serve outcome | Default HTTP | Response body |
| --- | --- | --- |
| `served` | 200 | `status`, `records_returned`, optional `continuation_token`, `correlation_ref` |
| `complete` | 200 | `status`, `records_returned`, `correlation_ref` |
| `invalid_cursor` | 400 | `status`, `block_reason`, `correlation_ref` (no record payloads) |
| `blocked_direction` | 403 | `status`, `block_reason`, `correlation_ref` |
| `throttled` | 429 | `status`, `block_reason`, `correlation_ref`; `Retry-After: 60` |

Blocked and throttled responses are produced by **016** `evaluate_serve_direction()` and
`served_read_outcome_from_gating()` before the read callback runs.

### Optional tracing and history

When **020** tracing is enabled, serve entrypoints follow the same middleware and span patterns as
receive views ([`tracing.md`](tracing.md)).

When **022** history is enabled, pass `with_history=True` on `ServeViewSettings` so serve requests
nest history context under the same operation scope.

## Related docs

- [`serve.md`](../iopp/docs/l4-services/serve.md) — **016** kit contracts and quickstart
- [`binding.md`](binding.md) — **014** shared binding package
- [`receive-bridges.md`](receive-bridges.md) — **019** alternate receive channels
- [`specs/023-django-outbound-serve-binding/quickstart.md`](../../../specs/023-django-outbound-serve-binding/quickstart.md)