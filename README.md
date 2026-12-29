# iopp_django
## Inbound & Outbound Pull & Push Django Integration

Shared Django binding adapters for `iopp` (feature **014**).

This package keeps Django-specific persistence, admin, and worker wiring out of the pure
`packages/iopp_http/src/iopp_http/` core while giving Django applications reusable queue, bookmark, crosswalk, and
operation-context adapters.

Adoption guide (subclassing, migrations, admin, workers, contracts):
[`docs/binding.md`](docs/binding.md).

Install for local development:

From the [iopp monorepo](https://github.com/iopp-kit/project) root (uses workspace `iopp` instead of the git pin):

```bash
uv sync --package iopp_http --extra dev
uv sync --directory packages/iopp_django --extra dev --extra tracing
uv run --directory packages/iopp_django pytest -q
```

Standalone clone (`iopp-kit/iopp_django`): `pyproject.toml` pins `iopp_http` from GitHub; use the repo’s `uv.lock`:

```bash
uv sync --locked --extra dev --extra tracing
uv run pytest -q
```

Regenerate package lockfiles from the monorepo after dependency changes: `python tools/lock_standalone_packages.py`.

## Core responsibilities

- abstract inbox, outbox, bookmark, dead-letter, and crosswalk models
- Django ORM adapters for queue and bookmark semantics
- reusable admin replay and rewind actions
- worker and management-command helpers that process work after commit
- Django entrypoint helpers that reuse the canonical operation context

## Admin registration

Use `register_queue_admin` and `register_bookmark_admin` (or `build_queue_admin` /
`build_bookmark_admin` for custom `ModelAdmin` bases) so operators get shared list filters and
actions. Application code supplies `ReplayHook` and `RewindHook` callables; the shared package
dispatches `ReplayActionRequest` / `BookmarkRewindRequest` and surfaces `blocked_reason` strings
when hooks decline an action.

Quick pattern:

```python
from django.contrib import admin

from iopp_django import register_bookmark_admin, register_queue_admin

from myapp.models import BookmarkRecordModel, InboxRecordModel

# my_inbox_replay / my_bookmark_rewind: app-owned ReplayHook / RewindHook callables

register_queue_admin(admin.site, InboxRecordModel, queue_kind="inbox", replay_hook=my_inbox_replay)
register_bookmark_admin(admin.site, BookmarkRecordModel, rewind_hook=my_bookmark_rewind)
```

Concrete `InboxRecordModel` / `BookmarkRecordModel` classes subclass
`AbstractInboxRecord` / `AbstractBookmarkRecord` in your app’s `models.py` (see
[binding.md](docs/binding.md)).

See [binding.md](docs/binding.md) for operator flows, POST fields, and
blocked-outcome behavior.

## Related documentation

- [binding.md](docs/binding.md) — facades, contract parity, validation
- [crosswalk-operations.md](../iopp/docs/domain/crosswalk-operations.md) — feature **021** `DjangoCrosswalkStore` and admin helpers
- [014 quickstart](../../specs/014-django-binding-adapters/quickstart.md) — focused pytest commands
- [observability-runbook.md](../iopp/docs/l1-transport/observability-runbook.md) — correlation context reused by `iopp_django.context`

## License

Apache License 2.0. See [LICENSE](LICENSE).