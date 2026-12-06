from django.db import models

from iopp_django.abstract import (
    AbstractBookmarkRecord,
    AbstractDeadLetterRecord,
    AbstractInboxRecord,
    AbstractOutboxRecord,
)
from iopp_django.crosswalk.models import AbstractCrosswalkRecord
from iopp_django.history.models import AbstractHistoryArchiveManifest
from iopp_django.review.abstract import (
    AbstractParityDiffRecord,
    AbstractParityRunRecord,
    AbstractSyncConflictRecord,
)


class InboxRecordModel(AbstractInboxRecord):
    class Meta:
        app_label = "testapp"


class OutboxRecordModel(AbstractOutboxRecord):
    class Meta:
        app_label = "testapp"


class DeadLetterRecordModel(AbstractDeadLetterRecord):
    class Meta:
        app_label = "testapp"


class BookmarkRecordModel(AbstractBookmarkRecord):
    class Meta:
        app_label = "testapp"


class ParityRunRecord(AbstractParityRunRecord):
    class Meta:
        app_label = "testapp"


class ParityDiffRecord(AbstractParityDiffRecord):
    class Meta:
        app_label = "testapp"


class SyncConflictRecord(AbstractSyncConflictRecord):
    class Meta:
        app_label = "testapp"


class CrosswalkRecordModel(AbstractCrosswalkRecord):
    class Meta:
        app_label = "testapp"


class HistoryTrackedModel(models.Model):
    name = models.CharField(max_length=128)
    updated_at = models.DateTimeField(auto_now=True)
    provider_etag = models.CharField(max_length=64, blank=True, default="")
    synced_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "testapp"


class HistoryArchiveManifestModel(AbstractHistoryArchiveManifest):
    class Meta:
        app_label = "testapp"
