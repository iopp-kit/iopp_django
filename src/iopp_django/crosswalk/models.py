from __future__ import annotations

from uuid import uuid4

from django.db import models
from django.utils import timezone
from iopp_http.crosswalk.models import CrosswalkStatus, MatchMethod


def _enum_choices(enum_type: type[CrosswalkStatus] | type[MatchMethod]) -> list[tuple[str, str]]:
    return [(member.value, member.value) for member in enum_type]


class AbstractCrosswalkRecord(models.Model):
    """Abstract crosswalk row aligned with **009** ``CrosswalkRow`` / ``CrosswalkTable``."""

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    provider = models.CharField(max_length=128)
    entity = models.CharField(max_length=128)
    scope_key = models.CharField(max_length=256)
    external_id_kind = models.CharField(max_length=64, default="primary")
    external_id = models.CharField(max_length=512)
    internal_id = models.UUIDField()
    status = models.CharField(
        max_length=32,
        choices=_enum_choices(CrosswalkStatus),
        default=CrosswalkStatus.ACTIVE.value,
    )
    match_method = models.CharField(max_length=32, choices=_enum_choices(MatchMethod))
    match_score = models.FloatField(null=True, blank=True)
    matched_by = models.CharField(max_length=128)
    matched_at = models.DateTimeField(default=timezone.now)
    superseded_by_id = models.UUIDField(null=True, blank=True)
    correlation_id = models.CharField(max_length=128, null=True, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True
        indexes = [
            models.Index(fields=["provider", "entity", "internal_id"]),
            models.Index(fields=["provider", "status"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "provider",
                    "entity",
                    "scope_key",
                    "external_id_kind",
                    "external_id",
                ],
                condition=models.Q(status=CrosswalkStatus.ACTIVE.value),
                name="%(app_label)s_%(class)s_uq_active_external",
            ),
        ]