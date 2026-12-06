from __future__ import annotations

import uuid

from django.db import models


class AbstractHistoryArchiveManifest(models.Model):
    """Abstract manifest row aligned with ``iopp.history.HistoryArchiveManifest`` metadata."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    retention_class = models.CharField(max_length=128)
    partition_from = models.DateTimeField()
    partition_to = models.DateTimeField()
    export_uri = models.CharField(max_length=2048)
    checksum = models.CharField(max_length=256)
    record_count = models.PositiveIntegerField()
    exported_at = models.DateTimeField()
    correlation_id = models.CharField(max_length=128, blank=True, default="")

    class Meta:
        abstract = True
        indexes = [
            models.Index(fields=["retention_class", "exported_at"]),
        ]