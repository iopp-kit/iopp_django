from __future__ import annotations

import pytest
from django.db import connection

from iopp_django.history.triggers import fetch_change_events


@pytest.fixture(autouse=True)
def clear_change_events() -> None:
    table = "change_event"
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            cursor.execute(f'DELETE FROM "{table}"')
        else:
            cursor.execute('DELETE FROM "history"."change_event"')
    yield
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            cursor.execute(f'DELETE FROM "{table}"')
        else:
            cursor.execute('DELETE FROM "history"."change_event"')


@pytest.fixture
def history_events():
    def _fetch(**kwargs: object) -> list[dict[str, object]]:
        return fetch_change_events(**kwargs)

    return _fetch