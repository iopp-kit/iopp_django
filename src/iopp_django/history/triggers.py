from __future__ import annotations

import contextvars
import json
from collections.abc import Collection, Iterable, Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID

from django.db import connection, connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.models import Model
from django.db.models.signals import post_delete, post_save, pre_save
from iopp.history.adapters import DEFAULT_IGNORED_FIELDS, is_bookkeeping_only_change

HISTORY_ACTOR_SETTING = "iopp.history_actor"
HISTORY_CORRELATION_SETTING = "iopp.history_correlation_id"

_REGISTERED_SQLITE_TRACKED: set[type[Model]] = set()
_SQLITE_PRIOR_STATE: dict[int, dict[str, object]] = {}
_SESSION_ACTOR: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "iopp_django_history_actor",
    default=None,
)
_SESSION_CORRELATION: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "iopp_django_history_correlation",
    default=None,
)


def change_event_qualified_name(schema: str, table: str) -> str:
    if connection.vendor == "postgresql":
        return f'"{schema}"."{table}"'
    return f'"{table}"'


def change_event_ddl(schema: str, table: str) -> list[str]:
    qualified = change_event_qualified_name(schema, table)
    statements: list[str] = []
    if connection.vendor == "postgresql":
        statements.append(f'CREATE SCHEMA IF NOT EXISTS "{schema}";')
    statements.append(
        f"""
        CREATE TABLE IF NOT EXISTS {qualified} (
            id BIGSERIAL PRIMARY KEY,
            table_name TEXT NOT NULL,
            pk TEXT NOT NULL,
            old JSONB,
            new JSONB,
            diff JSONB,
            actor TEXT,
            correlation_id TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """.strip()
    )
    if connection.vendor == "sqlite":
        # SQLite test harness uses plain JSON columns.
        statements = [
            f"""
            CREATE TABLE IF NOT EXISTS "{table}" (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_name TEXT NOT NULL,
                pk TEXT NOT NULL,
                old TEXT,
                new TEXT,
                diff TEXT,
                actor TEXT,
                correlation_id TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """.strip()
        ]
    return statements


def session_context_ddl() -> list[str]:
    if connection.vendor != "postgresql":
        return []
    return [
        f"""
        CREATE OR REPLACE FUNCTION iopp_history_set_context(
            actor text,
            correlation_id text
        ) RETURNS void AS $$
        BEGIN
            PERFORM set_config('{HISTORY_ACTOR_SETTING}', actor, true);
            PERFORM set_config('{HISTORY_CORRELATION_SETTING}', correlation_id, true);
        END;
        $$ LANGUAGE plpgsql;
        """.strip(),
        f"""
        CREATE OR REPLACE FUNCTION iopp_history_clear_context() RETURNS void AS $$
        BEGIN
            PERFORM set_config('{HISTORY_ACTOR_SETTING}', '', true);
            PERFORM set_config('{HISTORY_CORRELATION_SETTING}', '', true);
        END;
        $$ LANGUAGE plpgsql;
        """.strip(),
    ]


def _ignored_fields_sql_array(ignored_fields: Collection[str]) -> str:
    quoted = ", ".join(f"'{field}'" for field in sorted(ignored_fields))
    return f"ARRAY[{quoted}]::text[]"


def tracked_model_trigger_ddl(
    *,
    schema: str,
    table: str,
    tracked_table: str,
    ignored_fields: Collection[str],
) -> list[str]:
    if connection.vendor != "postgresql":
        return []
    event_table = change_event_qualified_name(schema, table)
    ignored_array = _ignored_fields_sql_array(ignored_fields)
    function_slug = tracked_table.replace('"', "").replace(".", "_")
    function_name = f"iopp_history_capture_{function_slug}"
    statements = [
        f"""
        CREATE OR REPLACE FUNCTION {function_name}() RETURNS trigger AS $$
        DECLARE
            old_json jsonb;
            new_json jsonb;
            diff_json jsonb := '{{}}'::jsonb;
            ignored_fields text[] := {ignored_array};
            field_name text;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                new_json := to_jsonb(NEW);
                INSERT INTO {event_table} (
                    table_name, pk, old, new, diff, actor, correlation_id
                ) VALUES (
                    TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME,
                    NEW.id::text,
                    NULL,
                    new_json,
                    NULL,
                    NULLIF(current_setting('{HISTORY_ACTOR_SETTING}', true), ''),
                    NULLIF(current_setting('{HISTORY_CORRELATION_SETTING}', true), '')
                );
                RETURN NEW;
            ELSIF TG_OP = 'UPDATE' THEN
                old_json := to_jsonb(OLD);
                new_json := to_jsonb(NEW);
                FOR field_name IN SELECT unnest(ignored_fields) LOOP
                    old_json := old_json - field_name;
                    new_json := new_json - field_name;
                END LOOP;
                IF old_json = new_json THEN
                    RETURN NEW;
                END IF;
                INSERT INTO {event_table} (
                    table_name, pk, old, new, diff, actor, correlation_id
                ) VALUES (
                    TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME,
                    NEW.id::text,
                    to_jsonb(OLD),
                    to_jsonb(NEW),
                    NULL,
                    NULLIF(current_setting('{HISTORY_ACTOR_SETTING}', true), ''),
                    NULLIF(current_setting('{HISTORY_CORRELATION_SETTING}', true), '')
                );
                RETURN NEW;
            ELSIF TG_OP = 'DELETE' THEN
                INSERT INTO {event_table} (
                    table_name, pk, old, new, diff, actor, correlation_id
                ) VALUES (
                    TG_TABLE_SCHEMA || '.' || TG_TABLE_NAME,
                    OLD.id::text,
                    to_jsonb(OLD),
                    NULL,
                    NULL,
                    NULLIF(current_setting('{HISTORY_ACTOR_SETTING}', true), ''),
                    NULLIF(current_setting('{HISTORY_CORRELATION_SETTING}', true), '')
                );
                RETURN OLD;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        """.strip(),
        f"""
        DROP TRIGGER IF EXISTS {function_name}_trigger ON {tracked_table};
        """.strip(),
        f"""
        CREATE TRIGGER {function_name}_trigger
        AFTER INSERT OR UPDATE OR DELETE ON {tracked_table}
        FOR EACH ROW EXECUTE FUNCTION {function_name}();
        """.strip(),
    ]
    return statements


def _execute_statements(using: BaseDatabaseWrapper, statements: Iterable[str]) -> None:
    with using.cursor() as cursor:
        for statement in statements:
            if statement:
                cursor.execute(statement)


def install_generic_history_trigger(
    *,
    using: BaseDatabaseWrapper | None = None,
    schema: str = "history",
    table: str = "change_event",
) -> None:
    db = using or connection
    _execute_statements(db, change_event_ddl(schema, table))
    _execute_statements(db, session_context_ddl())


def set_history_session_context(
    cursor: Any,
    *,
    actor: str | None,
    correlation_id: str | None,
) -> None:
    if connection.vendor == "postgresql":
        cursor.execute(
            "SELECT iopp_history_set_context(%s, %s);",
            [actor or "", correlation_id or ""],
        )
        return
    _SESSION_ACTOR.set(actor)
    _SESSION_CORRELATION.set(correlation_id)


def clear_history_session_context(cursor: Any) -> None:
    if connection.vendor == "postgresql":
        cursor.execute("SELECT iopp_history_clear_context();")
        return
    _SESSION_ACTOR.set(None)
    _SESSION_CORRELATION.set(None)


def register_history_tracked_model(
    model: type[Model],
    *,
    using: str | None = None,
    schema: str = "history",
    table: str = "change_event",
    ignored_fields: Collection[str] = DEFAULT_IGNORED_FIELDS,
) -> None:
    db = connections[using or "default"]
    install_generic_history_trigger(using=db, schema=schema, table=table)
    meta = model._meta
    tracked_table = meta.db_table
    if db.vendor == "postgresql":
        qualified = f'"{meta.db_table}"'
        if "." not in tracked_table and meta.app_label:
            qualified = f'"{meta.app_label}_{meta.model_name}"'
            if meta.db_table:
                qualified = f'"{meta.db_table}"'
        _execute_statements(
            db,
            tracked_model_trigger_ddl(
                schema=schema,
                table=table,
                tracked_table=qualified,
                ignored_fields=ignored_fields,
            ),
        )
        return
    _register_sqlite_capture(model, schema=schema, table=table, ignored_fields=ignored_fields)


def _register_sqlite_capture(
    model: type[Model],
    *,
    schema: str,
    table: str,
    ignored_fields: Collection[str],
) -> None:
    if model in _REGISTERED_SQLITE_TRACKED:
        return
    _REGISTERED_SQLITE_TRACKED.add(model)

    def _serialize_row(instance: Model) -> dict[str, object]:
        return {
            field.attname: _json_safe_value(getattr(instance, field.attname))
            for field in instance._meta.fields
        }

    def _remember_prior_state(
        sender: type[Model],
        instance: Model,
        **kwargs: object,
    ) -> None:
        if instance.pk is None:
            return
        prior = sender.objects.filter(pk=instance.pk).values().first()
        if prior is not None:
            _SQLITE_PRIOR_STATE[id(instance)] = {
                key: _json_safe_value(value) for key, value in dict(prior).items()
            }

    def _capture_save(
        sender: type[Model],
        instance: Model,
        created: bool,
        **kwargs: object,
    ) -> None:
        new_row = _serialize_row(instance)
        old_row = _SQLITE_PRIOR_STATE.pop(id(instance), None)
        if not created and old_row is not None and is_bookkeeping_only_change(
            old_row, new_row, ignored_fields=ignored_fields
        ):
            return
        _insert_change_event(
            schema=schema,
            table=table,
            table_name=instance._meta.db_table,
            pk=str(instance.pk),
            old_row=None if created else old_row,
            new_row=new_row,
        )

    def _capture_delete(sender: type[Model], instance: Model, **kwargs: object) -> None:
        old_row = _serialize_row(instance)
        _insert_change_event(
            schema=schema,
            table=table,
            table_name=instance._meta.db_table,
            pk=str(instance.pk),
            old_row=old_row,
            new_row=None,
        )

    pre_save.connect(_remember_prior_state, sender=model, weak=False)
    post_save.connect(_capture_save, sender=model, weak=False)
    post_delete.connect(_capture_delete, sender=model, weak=False)


def _insert_change_event(
    *,
    schema: str,
    table: str,
    table_name: str,
    pk: str,
    old_row: dict[str, object] | None,
    new_row: dict[str, object] | None,
) -> None:
    actor, correlation_id = _read_session_context_sqlite_safe()
    qualified = change_event_qualified_name(schema, table)
    old_payload = json.dumps(old_row, default=_json_default) if old_row is not None else None
    new_payload = json.dumps(new_row, default=_json_default) if new_row is not None else None
    with connection.cursor() as cursor:
        if connection.vendor == "sqlite":
            cursor.execute(
                f"""
                INSERT INTO "{table}" (
                    table_name, pk, old, new, diff, actor, correlation_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [table_name, pk, old_payload, new_payload, None, actor, correlation_id],
            )
            return
        cursor.execute(
            f"""
            INSERT INTO {qualified} (
                table_name, pk, old, new, diff, actor, correlation_id
            ) VALUES (%s, %s, %s::jsonb, %s::jsonb, NULL, %s, %s)
            """,
            [
                table_name,
                pk,
                old_payload,
                new_payload,
                actor,
                correlation_id,
            ],
        )


def _read_session_context_sqlite_safe() -> tuple[str | None, str | None]:
    if connection.vendor != "postgresql":
        return _SESSION_ACTOR.get(), _SESSION_CORRELATION.get()
    actor: str | None = None
    correlation: str | None = None
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting(%s, true);", [HISTORY_ACTOR_SETTING])
        row = cursor.fetchone()
        if row and row[0]:
            actor = str(row[0])
        cursor.execute("SELECT current_setting(%s, true);", [HISTORY_CORRELATION_SETTING])
        row = cursor.fetchone()
        if row and row[0]:
            correlation = str(row[0])
    return actor, correlation


def fetch_change_events(
    *,
    schema: str = "history",
    table: str = "change_event",
    table_name: str | None = None,
    pk: str | None = None,
) -> list[dict[str, object]]:
    qualified = change_event_qualified_name(schema, table)
    clauses: list[str] = []
    params: list[object] = []
    if table_name is not None:
        if connection.vendor == "sqlite":
            clauses.append("table_name = ?")
        else:
            clauses.append("table_name = %s")
        params.append(table_name)
    if pk is not None:
        if connection.vendor == "sqlite":
            clauses.append("pk = ?")
        else:
            clauses.append("pk = %s")
        params.append(pk)
    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        f"SELECT id, table_name, pk, old, new, actor, correlation_id "
        f"FROM {qualified}{where_sql} ORDER BY id"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        columns = [column[0] for column in cursor.description]
        rows: list[dict[str, object]] = []
        for raw in cursor.fetchall():
            row = dict(zip(columns, raw, strict=True))
            rows.append(row)
        return rows


def bookkeeping_fields_for_trigger(
    ignored_fields: Collection[str] = DEFAULT_IGNORED_FIELDS,
) -> Sequence[str]:
    return tuple(sorted(ignored_fields))


def _json_safe_value(value: object) -> object:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def _json_default(value: object) -> object:
    return _json_safe_value(value)