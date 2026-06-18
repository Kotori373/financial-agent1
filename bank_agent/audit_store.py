from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.db import get_database_file, is_database_file, migrate_json_records_once, read_json_records, write_json_records
from bank_agent.sensitive_data import mask_sensitive_text, sanitize_sensitive_data


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_AUDIT_FILE = ROOT / "data" / "audit_events.json"


def get_audit_file() -> Path:
    configured = os.environ.get("BANK_AGENT_AUDIT_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _read_events(audit_file: Path) -> list[dict]:
    if is_database_file(audit_file):
        if Path(audit_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("audit_events", DEFAULT_AUDIT_FILE, audit_file, "id")
        return read_json_records("audit_events", audit_file)
    if not audit_file.exists():
        return []
    try:
        data = json.loads(audit_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_events(events: list[dict], audit_file: Path) -> None:
    if is_database_file(audit_file):
        write_json_records("audit_events", events, audit_file, "id")
        return
    audit_file.parent.mkdir(parents=True, exist_ok=True)
    audit_file.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")


def _new_event_id(events: list[dict]) -> str:
    return "audit-event-%012d" % (len(events) + 1)


def append_audit_event(
    event_type: str,
    title: str,
    application_id: str = "",
    root_report_id: str = "",
    report_id: str = "",
    task_id: str = "",
    actor: str = "system",
    detail: str = "",
    before_status: str = "",
    after_status: str = "",
    metadata: Optional[dict] = None,
    created_at: str = "",
    audit_file: Optional[Path] = None,
    event_key: str = "",
) -> dict:
    if not event_type:
        raise ValueError("event_type is required")
    if not title:
        raise ValueError("title is required")

    audit_file = Path(audit_file) if audit_file else get_audit_file()
    events = _read_events(audit_file)
    if event_key:
        for event in events:
            if event.get("event_key") == event_key:
                return event

    record = {
        "id": _new_event_id(events),
        "event_key": event_key,
        "event_type": event_type,
        "title": title,
        "detail": mask_sensitive_text(detail or ""),
        "actor": actor or "system",
        "application_id": application_id or "",
        "root_report_id": root_report_id or "",
        "report_id": report_id or "",
        "task_id": task_id or "",
        "before_status": before_status or "",
        "after_status": after_status or "",
        "metadata": sanitize_sensitive_data(dict(metadata or {})),
        "created_at": created_at or _now_text(),
    }
    events.append(record)
    _write_events(events, audit_file)
    return record


def list_audit_events(
    application_id: Optional[str] = None,
    report_id: Optional[str] = None,
    task_id: Optional[str] = None,
    event_type: Optional[str] = None,
    audit_file: Optional[Path] = None,
) -> list[dict]:
    audit_file = Path(audit_file) if audit_file else get_audit_file()
    events = _read_events(audit_file)
    if application_id:
        events = [event for event in events if event.get("application_id") == application_id]
    if report_id:
        events = [event for event in events if event.get("report_id") == report_id]
    if task_id:
        events = [event for event in events if event.get("task_id") == task_id]
    if event_type:
        events = [event for event in events if event.get("event_type") == event_type]
    return sorted(events, key=lambda item: (item.get("created_at") or "", item.get("id") or ""))
