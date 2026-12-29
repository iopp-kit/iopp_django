# Django binding

`iopp_django` is the Django-specific sibling package for `iopp` (feature **014**).

Use it when an application wants to keep provider `api/` and `domain/` modules framework-free
while reusing shared Django persistence, admin actions, and worker entrypoints.

Related kit docs:

- [operator-review.md](../iopp/docs/domain/operator-review.md) — feature **018** parity and sync-conflict admin surfaces
- [observability-runbook.md](../iopp/docs/l1-transport/observability-runbook.md) — feature 007 context the binding reuses
- [tracing.md](tracing.md) — feature **020** opt-in OpenTelemetry middleware and entrypoint spans
- [outbox-runbook.md](../iopp/docs/l4-services/outbox-runbook.md) and [bookmark-operations.md](../iopp/docs/l4-services/bookmark-operations.md) — operator queues the binding surfaces in admin
- [pull-with-bookmarks.md](../iopp/docs/l4-services/pull-with-bookmarks.md) — bookmark semantics the ORM adapters preserve
- [scaffold.md](../iopp/docs/scaffold.md) — provider packages stay Django-free; host apps wire adapters
- [receive-bridges.md](receive-bridges.md) — feature **019** file-drop upload HTTP bridge
- [serve-bridges.md](serve-bridges.md) — feature **023** outbound serve poll HTTP bridge
- [crosswalk-operations.md](../iopp/docs/domain/crosswalk-operations.md) — feature **021** abstract crosswalk model and `DjangoCrosswalkStore`

Package install and validation: [`packages/iopp_django/README.md`](../README.md) and
[`specs/014-django-binding-adapters/quickstart.md`](../../../specs/014-django-binding-adapters/quickstart.md).

## What stays in `iopp`

- pure queue, bookmark, observability, and transport semantics
- provider-agnostic contracts and helpers
- architecture checks that keep the core Django-free

## What moves to `iopp_django`

- abstract inbox, outbox, bookmark, dead-letter, and crosswalk models
- Django ORM adapters for queue and bookmark flows
- admin replay and rewind actions
- management-command and worker helpers
- Django webhook receive entrypoints that reuse the canonical operation context
- **`iopp_django.exchange_log`**: re-exports `ExchangeLogRecord` / `build_safe_summary` from `iopp` plus
  an `ExchangeLogPort` protocol and `fail_open_record` for host ORM adapters (feature **420**).
- **`iopp_django.outbox.sync_policy`**: `SyncStateView`, `is_outbound_echo`, and `should_send_push`
  delegate to `iopp.policy`; host apps still build wire payloads and own outbox tables.

## Consuming-app subclassing and migrations

The shared package publishes **abstract** models only. Each Django application defines concrete
subclasses in its own app label, generates migrations, and owns table names and deployment.

1. Subclass the abstract records (`AbstractInboxRecord`, `AbstractOutboxRecord`,
   `AbstractBookmarkRecord`, `AbstractDeadLetterRecord`) in application `models.py`.
2. Set `class Meta: app_label = "<your_app>"` when the models live outside the default app config.
3. Run `makemigrations` / `migrate` in the host project — migrations never ship inside
   `iopp_django`.
4. Instantiate `DjangoInboxAdapter`, `DjangoOutboxAdapter`, or `DjangoBookmarkAdapter` with those
   concrete model classes.

The internal test harness follows the same pattern in
`packages/iopp_django/tests/testapp/models.py`.

**Ownership split**

| Layer | Owner |
| --- | --- |
| Field constraints, indexes, and state enums on abstract bases | `iopp_django` |
| Concrete tables, migrations, retention, and backups | consuming Django app |
| Replay, rewind, relay, and apply logic | consuming app hooks (provider / integration layer) |

Do not fork abstract field names to “match legacy tables.” Add a thin mapping layer in the app if
legacy column names differ; keep adapter inputs aligned with the shared contract.

## Fake-versus-adapter contract expectations

Contract tests in `packages/iopp_django/tests/contract/` exercise the same behaviors against
in-memory fakes and Django ORM adapters. When adding app-specific wiring, treat those tests as the
parity bar:

- **Inbox**: `put_if_new` deduplicates on `(provider, delivery_id)`; claim returns exclusive
  leases; processing state transitions match `iopp.state.inbox.store.InboxProcessingState`.
- **Outbox**: drafts receive deterministic idempotency keys; relay claims follow
  `iopp.outbox` relay policy; terminal states match `OutboxState`.
- **Bookmarks**: load, advance, and rewind respect `BookmarkMode` and correlation inheritance from
  feature 007 helpers when callers omit explicit IDs.

Adapters must not embed mapping, ownership, parity, or lifecycle decisions — only persistence and
claim semantics documented in
[`specs/014-django-binding-adapters/contracts/adapter-ports.md`](../../../specs/014-django-binding-adapters/contracts/adapter-ports.md).

Provider integration tests should continue to use in-memory fakes or SQLite-free unit tests in
`{provider}_integration/`; Django adapter parity is validated once in `iopp_django`, then apps
inject concrete models at the composition root.

## Standard admin registration and operator flows

Register queue and bookmark models with the shared admins so operators get consistent list filters,
search, and actions:

```python
from django.contrib import admin

from iopp_django import register_bookmark_admin, register_queue_admin

from myapp.models import BookmarkRecordModel, InboxRecordModel, OutboxRecordModel


def replay_inbox_rows(request):
    # dispatch to app-owned worker or re-enqueue processing
    ...


def replay_outbox_rows(request):
    ...


def rewind_bookmark(request):
    # validate window, then call domain/bookmark advance APIs
    ...


register_queue_admin(admin.site, InboxRecordModel, queue_kind="inbox", replay_hook=replay_inbox_rows)
register_queue_admin(admin.site, OutboxRecordModel, queue_kind="outbox", replay_hook=replay_outbox_rows)
register_bookmark_admin(admin.site, BookmarkRecordModel, rewind_hook=rewind_bookmark)
```

Use `build_queue_admin` / `build_bookmark_admin` instead when you need a custom `ModelAdmin`
subclass while still attaching the shared actions.

**Operator flows**

1. Filter queue rows by provider, resource, and processing state (inbox) or outbox state.
2. Select rows and run **Replay selected rows** — the shared action binds admin operation context,
   calls your `ReplayHook` with `ReplayActionRequest`, and summarizes accepted versus blocked rows.
3. For bookmarks, supply `target_position` JSON in the admin POST payload when running **Rewind
   selected bookmarks** — the shared action calls your `RewindHook` per row.

**Blocked outcomes**

Hooks return `ReplayActionResult` or `BookmarkRewindResult` with `status="blocked"` and an
operator-visible `blocked_reason`. The admin surfaces partial success: accepted counts plus warning
messages listing blocked reasons (see integration tests under
`packages/iopp_django/tests/integration/test_admin_*`). Never swallow blocked outcomes silently;
return a reason string suitable for audit logs.

Full action contracts:
[`specs/014-django-binding-adapters/contracts/admin-actions.md`](../../../specs/014-django-binding-adapters/contracts/admin-actions.md).

## Consuming-app facades

Keep application bridge files thin. The shared package owns framework mechanics; the app owns
provider business logic and composition.

### `models.py`

Concrete subclasses of the shared abstract records (see [Subclassing and migrations](#consuming-app-subclassing-and-migrations)).

### `admin.py`

Registration and hooks only — no provider API calls inside `ModelAdmin` subclasses. Dispatch replay
and rewind through callables registered with `register_*_admin`.

### `management/commands/`

Wrap worker loops with `run_management_command` so pull, relay, and inbox processing reuse feature
007 context:

```python
from iopp_django import run_inbox_worker_once, run_management_command

# Inside Command.handle:
run_management_command(
    provider="acme",
    direction="receive",
    operation="inbox.worker.once",
    callback=lambda: run_inbox_worker_once(adapter, limit=50, processor=process_row),
)
```

`run_inbox_worker_once` claims inside a short transaction and invokes `processor` only after
commit. Optional `on_claimed` wake-up callbacks are non-authoritative (for example, notifying a
queue consumer) and must not perform provider work inside the claim transaction.

### `container.py` (or equivalent wiring)

Generated providers scaffold a framework-neutral `container.py` when the **024** composition
profile is enabled. Use it as the substitution point for the examples below — see
[composition-scaffold.md](../iopp/docs/composition-scaffold.md) for the port → `iopp_django` mapping table.

Central place for adapter construction, `PushExecutor` / inbox processors, signature verifiers,
and admin hooks. Example receive wiring:

```python
from iopp_django import DjangoInboxAdapter, create_django_receive_view

inbox_adapter = DjangoInboxAdapter(InboxRecordModel)
receive_view = create_django_receive_view("acme", verifier, inbox_adapter)
```

URLconf maps paths to `receive_view`; verification and fast-ack behavior stay in the shared
`receive` module.

Context wrappers (`bind_request_operation_context`, `bind_admin_action_context`,
`bind_management_command_context`) are thin re-exports of `iopp.observability.operation_scope` —
do not fork correlation fields at the app layer.

Entrypoint contract:
[`specs/014-django-binding-adapters/contracts/entrypoint-context.md`](../../../specs/014-django-binding-adapters/contracts/entrypoint-context.md).

## Boundary enforcement

The binding package enforces its own internal layer order with `packages/iopp_django/.importlinter`.
It also has a package-boundary pytest guard that rejects provider-style `api` or `domain` imports
from `packages/iopp_django/src/iopp_django/`.

The pure core remains Django-free; see `packages/iopp_http/tests/architecture/test_core_modules_remain_django_free.py`.

## Validation

Run the core architecture guard from `packages/iopp_http/`:

```bash
pytest tests/architecture/test_core_modules_remain_django_free.py -q
```

Run the Django binding package tests from `packages/iopp_django/`:

```bash
pytest tests -q
```

Run the binding package import-linter from `packages/iopp_django/`:

```bash
python -m importlinter.cli --config .importlinter
```