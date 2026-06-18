from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_FILE = ROOT / "data" / "agent1.sqlite3"
DATABASE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}


def get_database_file() -> Path:
    configured = os.environ.get("BANK_AGENT_DB_FILE")
    return Path(configured) if configured else DEFAULT_DB_FILE


def is_database_file(path: Path) -> bool:
    return Path(path).suffix.lower() in DATABASE_SUFFIXES


def _connect(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_file)
    connection.execute("pragma journal_mode = wal")
    connection.execute("pragma foreign_keys = on")
    return connection


@contextmanager
def _connection(db_file: Path):
    connection = _connect(db_file)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(db_file: Path) -> None:
    with _connection(Path(db_file)) as connection:
        connection.execute(
            """
            create table if not exists json_records (
                namespace text not null,
                record_key text not null,
                row_order integer not null,
                payload text not null,
                primary key (namespace, record_key)
            )
            """
        )
        connection.execute(
            """
            create table if not exists storage_migrations (
                migration_key text primary key,
                applied_at text default current_timestamp
            )
            """
        )
        connection.execute("create index if not exists idx_json_records_namespace_order on json_records(namespace, row_order)")


def count_json_records(namespace: str, db_file: Path) -> int:
    initialize_database(db_file)
    with _connection(Path(db_file)) as connection:
        row = connection.execute(
            "select count(*) from json_records where namespace = ?",
            (namespace,),
        ).fetchone()
    return int(row[0] if row else 0)


def migration_key(namespace: str, source_path: Path) -> str:
    return "json:%s:%s" % (namespace, Path(source_path).resolve())


def is_migration_applied(namespace: str, source_path: Path, db_file: Path) -> bool:
    initialize_database(db_file)
    with _connection(Path(db_file)) as connection:
        row = connection.execute(
            "select 1 from storage_migrations where migration_key = ?",
            (migration_key(namespace, source_path),),
        ).fetchone()
    return bool(row)


def read_json_records(namespace: str, db_file: Path) -> list[dict]:
    initialize_database(db_file)
    with _connection(Path(db_file)) as connection:
        rows = connection.execute(
            "select payload from json_records where namespace = ? order by row_order",
            (namespace,),
        ).fetchall()
    records = []
    for row in rows:
        try:
            payload = json.loads(row[0])
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            records.append(payload)
    return records


def write_json_records(namespace: str, records: Iterable[dict], db_file: Path, key_field: str) -> None:
    normalized = [dict(record) for record in records if isinstance(record, dict)]
    initialize_database(db_file)
    with _connection(Path(db_file)) as connection:
        connection.execute("delete from json_records where namespace = ?", (namespace,))
        for index, record in enumerate(normalized):
            record_key = str(record.get(key_field) or "%012d" % index)
            connection.execute(
                """
                insert into json_records(namespace, record_key, row_order, payload)
                values (?, ?, ?, ?)
                """,
                (namespace, record_key, index, json.dumps(record, ensure_ascii=False, separators=(",", ":"))),
            )


def migrate_json_records_once(namespace: str, json_file: Path, db_file: Path, key_field: str) -> None:
    marker = migration_key(namespace, json_file)
    initialize_database(db_file)
    with _connection(Path(db_file)) as connection:
        migrated = connection.execute(
            "select 1 from storage_migrations where migration_key = ?",
            (marker,),
        ).fetchone()
        if migrated:
            return
        existing = connection.execute(
            "select 1 from json_records where namespace = ? limit 1",
            (namespace,),
        ).fetchone()
        if not existing and Path(json_file).exists():
            try:
                data = json.loads(Path(json_file).read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                data = []
            if isinstance(data, list):
                for index, record in enumerate(item for item in data if isinstance(item, dict)):
                    record_key = str(record.get(key_field) or "%012d" % index)
                    connection.execute(
                        """
                        insert into json_records(namespace, record_key, row_order, payload)
                        values (?, ?, ?, ?)
                        """,
                        (namespace, record_key, index, json.dumps(record, ensure_ascii=False, separators=(",", ":"))),
                    )
        connection.execute(
            "insert into storage_migrations(migration_key) values (?)",
            (marker,),
        )


def migrate_json_directory_records_once(namespace: str, json_dir: Path, db_file: Path, key_field: str) -> None:
    marker = migration_key(namespace, json_dir)
    initialize_database(db_file)
    with _connection(Path(db_file)) as connection:
        migrated = connection.execute(
            "select 1 from storage_migrations where migration_key = ?",
            (marker,),
        ).fetchone()
        if migrated:
            return
        existing = connection.execute(
            "select 1 from json_records where namespace = ? limit 1",
            (namespace,),
        ).fetchone()
        if not existing and Path(json_dir).exists():
            records = []
            for path in sorted(Path(json_dir).glob("*.json")):
                try:
                    record = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    continue
                if isinstance(record, dict):
                    records.append(record)
            for index, record in enumerate(records):
                record_key = str(record.get(key_field) or "%012d" % index)
                connection.execute(
                    """
                    insert into json_records(namespace, record_key, row_order, payload)
                    values (?, ?, ?, ?)
                    """,
                    (namespace, record_key, index, json.dumps(record, ensure_ascii=False, separators=(",", ":"))),
                )
        connection.execute(
            "insert into storage_migrations(migration_key) values (?)",
            (marker,),
        )
