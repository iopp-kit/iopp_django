# Django model change history binding

`iopp_django.history` implements blueprint §15 persistence helpers for Django integrations:
generic `history.change_event` capture, nested context bridges on **014** entrypoints, archive
manifest abstracts, and erasure execution facades atop **013** `iopp.history` contracts.

## PostgreSQL requirements

- Use a `history` schema in the **same database** as live models (see [`model-history.md`](../iopp/docs/domain/model-history.md)).
- Run `install_generic_history_trigger()` during migrations or bootstrap SQL.
- Register each tracked model with `register_history_tracked_model(Model)`.

The default capture path is the generic JSONB trigger plus session context setter. Optional
`django-pghistory` remains behind `select_history_adapter(prefer_rich_path=True)` with fork-pin
guidance for Django 6.1+.

## Context at entrypoints

1. Bind **007** observability with `iopp_django.context` helpers (`bind_request_operation_context`,
   `bind_management_command_context`, …).
2. Enable history on the same entrypoint with `with_history=True` (or nest `bind_history_context`
   manually).

```python
from iopp_django.context import bind_management_command_context

with bind_management_command_context(
    provider="acme",
    direction="pull",
    operation="contacts.sync",
    correlation_id=correlation_id,
    with_history=True,
    history_actor="system:management-command",
):
    ...
```

Receive views and worker bootstrap should follow the same pattern; read-only admin listings do not
need history binds. When session context is unset, events may record NULL actor or correlation
(compliance signal via `iopp.history.HISTORY_EVENTS_WITHOUT_CONTEXT_METRIC`).

## Manifests and erasure

- Subclass `AbstractHistoryArchiveManifest` for in-app export manifests.
- After `iopp.history.plan_erasure(...)`, run `DjangoErasureExecutor().execute(plan)` in the app
  composition root. Erasure audit metadata must not retain erased protected values.

## Verification

```bash
cd packages/iopp_django
pip install -e ../iopp
pip install -e ".[dev]"
pytest -q tests/integration/history/
python -m importlinter.cli --config .importlinter
```

SQLite-backed tests exercise insert/update suppression probes; bulk `QuerySet.update` and upsert
probes require PostgreSQL triggers per
[`specs/022-django-model-history-binding/contracts/generic-change-event-trigger.md`](../../../specs/022-django-model-history-binding/contracts/generic-change-event-trigger.md).