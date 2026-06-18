from __future__ import annotations

import json
from pathlib import Path

from bank_agent.application_store import DEFAULT_APPLICATION_FILE, get_application_file
from bank_agent.audit_store import DEFAULT_AUDIT_FILE, get_audit_file
from bank_agent.db import (
    count_json_records,
    get_database_file,
    is_database_file,
    is_migration_applied,
    migrate_json_directory_records_once,
    migrate_json_records_once,
)
from bank_agent.document_store import DEFAULT_DOCUMENT_INDEX, get_document_index_file
from bank_agent.exception_store import DEFAULT_EXCEPTION_FILE, get_exception_file
from bank_agent.notification_store import DEFAULT_NOTIFICATION_FILE, get_notification_file
from bank_agent.report_store import DEFAULT_REPORT_DIR, get_report_dir
from bank_agent.review_store import DEFAULT_REVIEW_FILE, get_review_file
from bank_agent.session_store import DEFAULT_SESSION_FILE, get_session_file
from bank_agent.task_store import DEFAULT_TASK_FILE, get_task_file


STORAGE_TABLES = [
    ("applications", get_application_file, DEFAULT_APPLICATION_FILE, "application_id", "file"),
    ("audit_events", get_audit_file, DEFAULT_AUDIT_FILE, "id", "file"),
    ("notifications", get_notification_file, DEFAULT_NOTIFICATION_FILE, "id", "file"),
    ("sessions", get_session_file, DEFAULT_SESSION_FILE, "session_token", "file"),
    ("agent_tasks", get_task_file, DEFAULT_TASK_FILE, "id", "file"),
    ("manual_reviews", get_review_file, DEFAULT_REVIEW_FILE, "id", "file"),
    ("document_uploads", get_document_index_file, DEFAULT_DOCUMENT_INDEX, "id", "file"),
    ("exception_tasks", get_exception_file, DEFAULT_EXCEPTION_FILE, "id", "file"),
    ("reports", get_report_dir, DEFAULT_REPORT_DIR, "id", "directory"),
]


def _json_file_count(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return 0
    return len(data) if isinstance(data, list) else 0


def _json_directory_count(path: Path) -> int:
    if not path.exists():
        return 0
    count = 0
    for item in path.glob("*.json"):
        try:
            record = json.loads(item.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            count += 1
    return count


def _ensure_default_migration(name: str, current_path: Path, legacy_path: Path, key_field: str, source_type: str) -> None:
    if not is_database_file(current_path):
        return
    if current_path.resolve() != get_database_file().resolve():
        return
    if source_type == "directory":
        migrate_json_directory_records_once(name, legacy_path, current_path, key_field)
    else:
        migrate_json_records_once(name, legacy_path, current_path, key_field)


def build_storage_status() -> dict:
    db_file = get_database_file()
    tables = []
    record_counts = {}
    database_table_count = 0

    for name, path_getter, legacy_path, key_field, source_type in STORAGE_TABLES:
        current_path = Path(path_getter())
        uses_database = is_database_file(current_path)
        _ensure_default_migration(name, current_path, Path(legacy_path), key_field, source_type)
        if uses_database:
            count = count_json_records(name, current_path)
            storage_kind = "sqlite"
            database_table_count += 1
            migrated = is_migration_applied(name, Path(legacy_path), current_path)
        elif source_type == "directory":
            count = _json_directory_count(current_path)
            storage_kind = "json_directory"
            migrated = False
        else:
            count = _json_file_count(current_path)
            storage_kind = "json_file"
            migrated = False

        record_counts[name] = count
        tables.append(
            {
                "name": name,
                "storage": storage_kind,
                "records": count,
                "path": str(current_path),
                "legacy_path": str(Path(legacy_path)),
                "migration_applied": migrated,
            }
        )

    if database_table_count == len(STORAGE_TABLES):
        mode = "sqlite"
    elif database_table_count == 0:
        mode = "json"
    else:
        mode = "mixed"

    return {
        "mode": mode,
        "database_path": str(db_file),
        "database_exists": db_file.exists(),
        "database_size_bytes": db_file.stat().st_size if db_file.exists() else 0,
        "record_counts": record_counts,
        "tables": tables,
    }
