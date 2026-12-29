from __future__ import annotations

from uuid import uuid4

from django.db import models
from django.utils import timezone
from iopp_http.state.bookmarks.models import BookmarkMode
from iopp_http.state.inbox.store import InboxProcessingState
from iopp_http.state.outbox.models import OutboxState


def _enum_choices(
    values: type[InboxProcessingState] | type[OutboxState] | type[BookmarkMode],
) -> list[tuple[str, str]]:
    return [(member.value, member.value) for member in values]


class QueueKind(models.TextChoices):
    INBOX = "inbox", "inbox"
    OUTBOX = "outbox", "outbox"
    DEAD_LETTER = "dead_letter", "dead_letter"


class DeadLetterStatus(models.TextChoices):
    PENDING = "pending", "pending"
    REPLAYED = "replayed", "replayed"
    BLOCKED = "blocked", "blocked"


class AbstractQueueRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    provider = models.CharField(max_length=128)
    resource = models.CharField(max_length=128, null=True, blank=True)
    correlation_id = models.CharField(max_length=128, null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    lease_until = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True
        indexes = [
            models.Index(fields=["provider", "created_at"]),
            models.Index(fields=["provider", "resource", "created_at"]),
        ]

    @property
    def string_id(self) -> str:
        return str(self.pk)


class AbstractInboxRecord(AbstractQueueRecord):
    delivery_id = models.CharField(max_length=256)
    tolerance_deadline = models.DateTimeField()
    processing_state = models.CharField(
        max_length=32,
        choices=_enum_choices(InboxProcessingState),
        default=InboxProcessingState.RECEIVED,
    )
    payload_storage = models.TextField()

    class Meta(AbstractQueueRecord.Meta):
        abstract = True
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "delivery_id"],
                name="%(app_label)s_%(class)s_uq_provider_delivery",
            )
        ]
        indexes = [
            models.Index(fields=["provider", "processing_state", "created_at"]),
            models.Index(fields=["provider", "resource", "processing_state"]),
        ]


class AbstractOutboxRecord(AbstractQueueRecord):
    operation = models.CharField(max_length=128)
    idempotency_key = models.CharField(max_length=128, unique=True)
    payload_ref = models.JSONField()
    state = models.CharField(
        max_length=32,
        choices=_enum_choices(OutboxState),
        default=OutboxState.PENDING,
    )
    last_error_kind = models.CharField(max_length=64, null=True, blank=True)

    class Meta(AbstractQueueRecord.Meta):
        abstract = True
        indexes = [
            models.Index(fields=["provider", "state", "created_at"]),
            models.Index(fields=["provider", "resource", "state"]),
        ]


class AbstractDeadLetterRecord(AbstractQueueRecord):
    queue_kind = models.CharField(max_length=32, choices=QueueKind.choices)
    status = models.CharField(
        max_length=32,
        choices=DeadLetterStatus.choices,
        default=DeadLetterStatus.PENDING,
    )
    payload_ref = models.JSONField(default=dict)
    last_error_kind = models.CharField(max_length=64, null=True, blank=True)
    blocked_reason = models.TextField(null=True, blank=True)

    class Meta(AbstractQueueRecord.Meta):
        abstract = True
        indexes = [
            models.Index(fields=["provider", "queue_kind", "status"]),
            models.Index(fields=["provider", "resource", "status"]),
        ]


class AbstractBookmarkRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    provider = models.CharField(max_length=128)
    resource = models.CharField(max_length=128)
    mode = models.CharField(
        max_length=32,
        choices=_enum_choices(BookmarkMode),
    )
    position = models.JSONField()
    overlap_seconds = models.FloatField(default=300.0)
    correlation_id = models.CharField(max_length=128, null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "resource", "mode"],
                name="%(app_label)s_%(class)s_uq_provider_resource_mode",
            )
        ]
        indexes = [
            models.Index(fields=["provider", "resource", "mode"]),
            models.Index(fields=["provider", "updated_at"]),
        ]
