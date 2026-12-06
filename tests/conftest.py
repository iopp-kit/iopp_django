from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from iopp_django.history.triggers import (
    install_generic_history_trigger,
    register_history_tracked_model,
)
from tests.testapp.models import (
    BookmarkRecordModel,
    CrosswalkRecordModel,
    DeadLetterRecordModel,
    HistoryArchiveManifestModel,
    HistoryTrackedModel,
    InboxRecordModel,
    OutboxRecordModel,
    ParityDiffRecord,
    ParityRunRecord,
    SyncConflictRecord,
)

_TEST_MODELS = (
    InboxRecordModel,
    OutboxRecordModel,
    DeadLetterRecordModel,
    BookmarkRecordModel,
    ParityRunRecord,
    ParityDiffRecord,
    SyncConflictRecord,
    CrosswalkRecordModel,
    HistoryTrackedModel,
    HistoryArchiveManifestModel,
)


@pytest.fixture(scope="session", autouse=True)
def create_testapp_tables(django_db_setup, django_db_blocker) -> None:
    with django_db_blocker.unblock():
        existing_tables = set(connection.introspection.table_names())
        with connection.schema_editor() as editor:
            for model in _TEST_MODELS:
                if model._meta.db_table not in existing_tables:
                    editor.create_model(model)
        install_generic_history_trigger()
        register_history_tracked_model(HistoryTrackedModel)
        yield


@pytest.fixture
def admin_user(db):
    user_model = get_user_model()
    return user_model.objects.create_user(username="operator", password="secret")
