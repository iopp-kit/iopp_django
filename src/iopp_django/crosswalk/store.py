from __future__ import annotations

import threading
from typing import TypeVar
from uuid import UUID, uuid4

from django.db import DatabaseError, IntegrityError, transaction
from django.utils import timezone
from iopp_http.crosswalk.errors import CrosswalkStorageError
from iopp_http.crosswalk.models import CrosswalkRow, CrosswalkStatus, MatchMethod
from iopp_http.crosswalk.outcomes import Found, NotFound, ResolutionOutcome

from iopp_django.crosswalk.models import AbstractCrosswalkRecord

_CrosswalkModel = TypeVar("_CrosswalkModel", bound=AbstractCrosswalkRecord)


def _model_to_row(instance: AbstractCrosswalkRecord) -> CrosswalkRow:
    return CrosswalkRow(
        id=instance.pk,
        provider=instance.provider,
        entity=instance.entity,
        scope_key=instance.scope_key,
        external_id_kind=instance.external_id_kind,
        external_id=instance.external_id,
        internal_id=instance.internal_id,
        status=CrosswalkStatus(instance.status),
        match_method=MatchMethod(instance.match_method),
        match_score=instance.match_score,
        matched_by=instance.matched_by,
        matched_at=instance.matched_at,
        superseded_by_id=instance.superseded_by_id,
        correlation_id=instance.correlation_id,
        updated_at=instance.updated_at,
    )


class DjangoCrosswalkStore:
    def __init__(self, model: type[_CrosswalkModel]) -> None:
        self._model = model
        self._link_lock = threading.Lock()

    def lookup_by_external(
        self,
        provider: str,
        entity: str,
        scope_key: str,
        external_id: str,
        *,
        external_id_kind: str = "primary",
    ) -> ResolutionOutcome:
        try:
            row = (
                self._model.objects.filter(
                    provider=provider,
                    entity=entity,
                    scope_key=scope_key,
                    external_id_kind=external_id_kind,
                    external_id=external_id,
                    status=CrosswalkStatus.ACTIVE.value,
                )
                .order_by("updated_at")
                .first()
            )
            if row is None:
                return NotFound(external_id=external_id)
            return Found(internal_id=row.internal_id)
        except DatabaseError as error:
            raise CrosswalkStorageError(str(error)) from error

    def lookup_by_internal(
        self,
        internal_id: UUID,
        provider: str,
        entity: str,
    ) -> list[CrosswalkRow]:
        rows = self._model.objects.filter(
            internal_id=internal_id,
            provider=provider,
            entity=entity,
        ).order_by("updated_at")
        return [_model_to_row(row) for row in rows]

    def link_active(
        self,
        *,
        provider: str,
        entity: str,
        scope_key: str,
        external_id: str,
        internal_id: UUID,
        match_method: MatchMethod,
        matched_by: str,
        external_id_kind: str = "primary",
        match_score: float | None = None,
        correlation_id: str | None = None,
    ) -> CrosswalkRow:
        with self._link_lock:
            return self._link_active_unlocked(
                provider=provider,
                entity=entity,
                scope_key=scope_key,
                external_id=external_id,
                internal_id=internal_id,
                match_method=match_method,
                matched_by=matched_by,
                external_id_kind=external_id_kind,
                match_score=match_score,
                correlation_id=correlation_id,
            )

    def _link_active_unlocked(
        self,
        *,
        provider: str,
        entity: str,
        scope_key: str,
        external_id: str,
        internal_id: UUID,
        match_method: MatchMethod,
        matched_by: str,
        external_id_kind: str = "primary",
        match_score: float | None = None,
        correlation_id: str | None = None,
    ) -> CrosswalkRow:
        existing = (
            self._model.objects.filter(
                provider=provider,
                entity=entity,
                scope_key=scope_key,
                external_id_kind=external_id_kind,
                external_id=external_id,
                status=CrosswalkStatus.ACTIVE.value,
            )
            .order_by("updated_at")
            .first()
        )
        if existing is not None:
            return _model_to_row(existing)
        now = timezone.now()
        try:
            with transaction.atomic():
                created = self._model.objects.create(
                    id=uuid4(),
                    provider=provider,
                    entity=entity,
                    scope_key=scope_key,
                    external_id_kind=external_id_kind,
                    external_id=external_id,
                    internal_id=internal_id,
                    status=CrosswalkStatus.ACTIVE.value,
                    match_method=match_method.value,
                    match_score=match_score,
                    matched_by=matched_by,
                    matched_at=now,
                    correlation_id=correlation_id,
                    updated_at=now,
                )
        except IntegrityError as error:
            winner = (
                self._model.objects.filter(
                    provider=provider,
                    entity=entity,
                    scope_key=scope_key,
                    external_id_kind=external_id_kind,
                    external_id=external_id,
                    status=CrosswalkStatus.ACTIVE.value,
                )
                .order_by("updated_at")
                .first()
            )
            if winner is None:
                raise CrosswalkStorageError(
                    "unique constraint violated without active winner row"
                ) from error
            return _model_to_row(winner)
        return _model_to_row(created)

    def archive_provider(self, provider: str) -> int:
        now = timezone.now()
        return self._model.objects.filter(
            provider=provider,
            status=CrosswalkStatus.ACTIVE.value,
        ).update(status=CrosswalkStatus.RETIRED.value, updated_at=now)