# Django OpenTelemetry tracing (020)

Opt-in Django tracing for integration entrypoints via `iopp_django.tracing`. Default
installs stay OTEL-free; enable tracing only when your application configures exporters
and sampling.

Related docs:

- [binding.md](binding.md) — context bridges and receive entrypoints (**014**)
- [receive-bridges.md](receive-bridges.md) — file-drop routes (**019**)
- [observability-runbook.md](../iopp/docs/l1-transport/observability-runbook.md) — correlation, log keys, and httpx spans (**007**)

## Install

```bash
pip install "iopp-django[tracing]"
```

## Configure once per process

Call `configure_django_tracing` from your Django `AppConfig.ready` (or equivalent):

```python
from iopp_django.tracing import TracingSettings, configure_django_tracing

configure_django_tracing(
    TracingSettings(enabled=True, service_name="my-integration"),
)
```

When `enabled` is false, configuration is a no-op. When `enabled` is true and OTEL
packages are missing, configuration raises `ImportError` pointing at `iopp-django[tracing]`.

## Middleware order

Add `iopp_django.tracing.middleware.DjangoTracingMiddleware` **early** in `MIDDLEWARE`,
before security or session middleware that should run inside the trace, and before receive
views execute:

```python
MIDDLEWARE = [
    "iopp_django.tracing.middleware.DjangoTracingMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # ...
]
```

The middleware opens a server span per request and sets `http.method`, `http.route`, and
`http.status_code`. It never reads `request.body` or uploads for span attributes.

### Smoke / integration test settings

The `iopp_django` test project keeps tracing off in `tests/settings.py` by default.
Tracing integration tests install the `[tracing]` extra and call `configure_django_tracing`
from fixtures. Do not add the middleware to global test settings unless every test expects
OTEL.

## Allowed span attributes

| Attribute | Source |
| --- | --- |
| `http.method` | Request method |
| `http.route` | Request path |
| `http.status_code` | Response status |
| `provider`, `direction`, `operation`, `resource`, `run_id`, `mechanism` | `entrypoint_span` helper |

Forbidden on spans: request bodies, webhook payloads, upload bytes, tokens, and deny-listed
PII. Reference inbox/outbox IDs in logs only.

## Workers and management commands

Wrap non-HTTP entrypoints with `entrypoint_span` **outside** `bind_management_command_context`
so correlation and trace context nest correctly:

```python
from iopp_django import bind_management_command_context, entrypoint_span

with entrypoint_span(
    provider="acme",
    direction="pull",
    operation="bookmarks.sync",
    resource="contacts",
    run_id=run_id,
    enabled=tracing_enabled,
):
    with bind_management_command_context(
        provider="acme",
        direction="pull",
        operation="bookmarks.sync",
        resource="contacts",
        correlation_id=correlation_id,
        run_id=run_id,
    ):
        ...
```

Use the same pattern around inbox/outbox worker claim loops before calling row processors.

## Receive bridges (**014** / **019**)

Webhook receive views from `create_django_receive_view` and file-drop routes from
`create_django_file_drop_receive_view` need no code changes. Mount both route families on
the same middleware stack so HTTP receive and file-drop uploads share tracing behavior.

## Outbound child spans (**001**)

Enable httpx OpenTelemetry instrumentation in the same process when you need provider
calls as child spans. See [observability-runbook.md](../iopp/docs/l1-transport/observability-runbook.md).

## ASGI

WSGI and ASGI deployments use the same middleware class. Span continuity across async
workers depends on your ASGI server and context propagation; the binding does not mandate
a specific server. Keep one `configure_django_tracing` call per process.

## Structlog

Use `configure_integration_logging()` from **007**; the trace processor calls
`current_trace_id()` and adds `trace_id` when a span is active. Redaction deny-list rules
still apply.