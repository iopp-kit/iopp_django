from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from django.db import models
from django.utils import timezone


class ParityRunStatus(models.TextChoices):
    PASS = "pass", "pass"
    WARN = "warn", "warn"
    FAIL = "fail", "fail"


class ParityDiffClassification(models.TextChoices):
    EXPECTED_TRANSFORM = "expected_transform", "expected_transform"
    LEGACY_NEWER = "legacy_newer", "legacy_newer"
    NEW_NEWER = "new_newer", "new_newer"
    DEFECT = "defect", "defect"
    ORPHAN = "orphan", "orphan"


class SyncConflictStatus(models.TextChoices):
    OPEN = "open", "open"
    RESOLVED = "resolved", "resolved"
    DISMISSED = "dismissed", "dismissed"


class SyncConflictResolution(models.TextChoices):
    KEEP_OURS = "keep_ours", "keep_ours"
    KEEP_THEIRS = "keep_theirs", "keep_theirs"
    ECHO_DISMISS = "echo_dismiss", "echo_dismiss"


class AbstractParityRunRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    provider = models.CharField(max_length=128)
    entity_set = models.CharField(max_length=128)
    phase = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=ParityRunStatus.choices)
    match_ratio = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal("0"))
    orphan_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    thresholds_json = models.JSONField(default=dict, blank=True)
    special_category = models.BooleanField(default=False)

    class Meta:
        abstract = True
        indexes = [
            models.Index(fields=["provider", "started_at"]),
            models.Index(fields=["provider", "phase", "status"]),
        ]

    @property
    def string_id(self) -> str:
        return str(self.pk)


class AbstractParityDiffRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    run = models.ForeignKey(
        "ParityRunRecord",
        on_delete=models.CASCADE,
        related_name="diffs",
    )
    record_key = models.CharField(max_length=256)
    field_name = models.CharField(max_length=128, null=True, blank=True)
    classification = models.CharField(max_length=32, choices=ParityDiffClassification.choices)
    ours_masked = models.TextField(blank=True, default="")
    theirs_masked = models.TextField(blank=True, default="")

    class Meta:
        abstract = True
        indexes = [
            models.Index(fields=["run", "classification"]),
            models.Index(fields=["record_key"]),
        ]


class AbstractSyncConflictRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    provider = models.CharField(max_length=128)
    entity = models.CharField(max_length=128)
    field_name = models.CharField(max_length=128)
    phase = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16,
        choices=SyncConflictStatus.choices,
        default=SyncConflictStatus.OPEN,
    )
    ours_value_masked = models.TextField(blank=True, default="")
    theirs_value_masked = models.TextField(blank=True, default="")
    base_value_masked = models.TextField(null=True, blank=True)
    opened_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution = models.CharField(
        max_length=32,
        choices=SyncConflictResolution.choices,
        null=True,
        blank=True,
    )
    resolved_by = models.CharField(max_length=128, null=True, blank=True)

    class Meta:
        abstract = True
        indexes = [
            models.Index(fields=["provider", "status", "opened_at"]),
            models.Index(fields=["provider", "entity", "status"]),
        ]
        permissions = [
            ("resolve_sync_conflict", "Can resolve or dismiss sync conflicts"),
        ]

    @property
    def string_id(self) -> str:
        return str(self.pk)