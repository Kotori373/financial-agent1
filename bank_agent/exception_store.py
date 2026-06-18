from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.audit_store import append_audit_event
from bank_agent.db import get_database_file, is_database_file, migrate_json_records_once, read_json_records, write_json_records


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXCEPTION_FILE = ROOT / "data" / "exception_tasks.json"
EXCEPTION_STATUSES = {"open", "retried", "ignored", "escalated"}
ACTION_EVENT_TYPES = {
    "retried": "exception_retried",
    "ignored": "exception_ignored",
    "escalated": "exception_escalated",
}
ACTION_TITLES = {
    "retried": "异常任务重试",
    "ignored": "异常任务忽略",
    "escalated": "异常任务转人工",
}


def get_exception_file() -> Path:
    configured = os.environ.get("BANK_AGENT_EXCEPTION_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _read_tasks(exception_file: Path) -> list[dict]:
    if is_database_file(exception_file):
        if Path(exception_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("exception_tasks", DEFAULT_EXCEPTION_FILE, exception_file, "id")
        return read_json_records("exception_tasks", exception_file)
    if not exception_file.exists():
        return []
    try:
        data = json.loads(exception_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_tasks(tasks: list[dict], exception_file: Path) -> None:
    if is_database_file(exception_file):
        write_json_records("exception_tasks", tasks, exception_file, "id")
        return
    exception_file.parent.mkdir(parents=True, exist_ok=True)
    exception_file.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")


def _task_summary(task: dict) -> dict:
    return {
        "exception_type": task.get("exception_type") or "",
        "source": task.get("source") or "",
        "status": task.get("status") or "",
        "retry_count": task.get("retry_count") or 0,
    }


def _record_exception_audit(
    task: dict,
    event_type: str,
    title: str,
    actor: str,
    detail: str,
    before_status: str = "",
    after_status: str = "",
    audit_file: Optional[Path] = None,
) -> dict:
    return append_audit_event(
        event_type=event_type,
        title=title,
        detail=detail or task.get("detail") or "",
        actor=actor or "system",
        report_id=task.get("report_id") or "",
        task_id=task.get("id") or "",
        before_status=before_status,
        after_status=after_status,
        metadata=dict(task.get("metadata") or {}, **_task_summary(task)),
        audit_file=audit_file,
    )


def create_exception_task(
    exception_type: str,
    title: str,
    detail: str,
    source: str,
    report_id: str = "",
    application_id: str = "",
    related_task_id: str = "",
    retry_payload: Optional[dict] = None,
    metadata: Optional[dict] = None,
    retryable: bool = True,
    exception_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    if not exception_type:
        raise ValueError("exception_type is required")
    if not title:
        raise ValueError("title is required")
    if not source:
        raise ValueError("source is required")

    exception_file = Path(exception_file) if exception_file else get_exception_file()
    tasks = _read_tasks(exception_file)
    now = _now_text()
    task = {
        "id": "exception-task-%s" % uuid.uuid4().hex[:12],
        "exception_type": exception_type,
        "title": title,
        "detail": detail or "",
        "source": source,
        "status": "open",
        "report_id": report_id or "",
        "application_id": application_id or "",
        "related_task_id": related_task_id or "",
        "retryable": bool(retryable),
        "retry_count": 0,
        "retry_payload": dict(retry_payload or {}),
        "metadata": dict(metadata or {}),
        "last_action": {},
        "created_at": now,
        "updated_at": now,
    }
    tasks.append(task)
    _write_tasks(tasks, exception_file)
    _record_exception_audit(
        task,
        event_type="exception_created",
        title="异常任务创建",
        actor="system",
        detail=task["detail"],
        after_status="open",
        audit_file=audit_file,
    )
    return task


def list_exception_tasks(status: Optional[str] = None, exception_file: Optional[Path] = None) -> list[dict]:
    exception_file = Path(exception_file) if exception_file else get_exception_file()
    tasks = _read_tasks(exception_file)
    if status:
        if status not in EXCEPTION_STATUSES:
            raise ValueError("status is invalid")
        tasks = [task for task in tasks if task.get("status") == status]
    return sorted(tasks, key=lambda item: (item.get("created_at") or "", item.get("id") or ""), reverse=True)


def _find_task(task_id: str, exception_file: Path) -> tuple[list[dict], dict]:
    tasks = _read_tasks(exception_file)
    for task in tasks:
        if task.get("id") == task_id:
            return tasks, task
    raise FileNotFoundError("exception task not found")


def _update_exception_status(
    task_id: str,
    status: str,
    actor: str,
    comment: str = "",
    exception_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    if status not in ACTION_EVENT_TYPES:
        raise ValueError("status is invalid")
    exception_file = Path(exception_file) if exception_file else get_exception_file()
    tasks, task = _find_task(task_id, exception_file)
    before_status = task.get("status") or ""
    if before_status != "open":
        raise ValueError("only open exception tasks can be handled")
    if status == "retried" and not task.get("retryable", True):
        raise ValueError("exception task is not retryable")

    task["status"] = status
    task["updated_at"] = _now_text()
    if status == "retried":
        task["retry_count"] = int(task.get("retry_count") or 0) + 1
    task["last_action"] = {
        "action": status,
        "actor": actor or "system",
        "comment": comment or "",
        "created_at": task["updated_at"],
    }
    _write_tasks(tasks, exception_file)
    _record_exception_audit(
        task,
        event_type=ACTION_EVENT_TYPES[status],
        title=ACTION_TITLES[status],
        actor=actor or "system",
        detail=comment or task.get("detail") or "",
        before_status=before_status,
        after_status=status,
        audit_file=audit_file,
    )
    return task


def retry_exception_task(
    task_id: str,
    actor: str,
    comment: str = "",
    exception_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    return _update_exception_status(task_id, "retried", actor, comment, exception_file, audit_file)


def ignore_exception_task(
    task_id: str,
    actor: str,
    comment: str = "",
    exception_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    return _update_exception_status(task_id, "ignored", actor, comment, exception_file, audit_file)


def escalate_exception_task(
    task_id: str,
    actor: str,
    comment: str = "",
    exception_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    return _update_exception_status(task_id, "escalated", actor, comment, exception_file, audit_file)
