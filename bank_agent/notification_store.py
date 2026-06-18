from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.application_store import get_application_by_report_id
from bank_agent.audit_store import append_audit_event, get_audit_file, list_audit_events
from bank_agent.db import get_database_file, is_database_file, migrate_json_records_once, read_json_records, write_json_records
from bank_agent.permission_matrix import task_required_role
from bank_agent.task_store import get_task_file, list_agent_tasks


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NOTIFICATION_FILE = ROOT / "data" / "notifications.json"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
NOTIFICATION_STATUSES = {"pending", "read", "reminded", "closed", "unread"}
STATUS_ALIASES = {"unread": "pending"}
DELIVERY_CHANNELS = ("sms", "email", "wecom")

EVENT_NOTIFICATION_TYPES = {
    "task_permission_denied": ("permission_denied", "high"),
    "approval_role_mismatch": ("approval_role_mismatch", "high"),
    "exception_created": ("exception_created", "critical"),
}


def get_notification_file() -> Path:
    configured = os.environ.get("BANK_AGENT_NOTIFICATION_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _read_notifications(notification_file: Path) -> list[dict]:
    if is_database_file(notification_file):
        if Path(notification_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("notifications", DEFAULT_NOTIFICATION_FILE, notification_file, "id")
        return read_json_records("notifications", notification_file)
    if not notification_file.exists():
        return []
    try:
        data = json.loads(notification_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_notifications(notifications: list[dict], notification_file: Path) -> None:
    if is_database_file(notification_file):
        write_json_records("notifications", notifications, notification_file, "id")
        return
    notification_file.parent.mkdir(parents=True, exist_ok=True)
    notification_file.write_text(json.dumps(notifications, ensure_ascii=False, indent=2), encoding="utf-8")


def _new_notification_id(notifications: list[dict]) -> str:
    return "notification-%012d" % (len(notifications) + 1)


def _normalize_status(status: str) -> str:
    return STATUS_ALIASES.get(str(status or "").strip(), str(status or "").strip())


def _default_delivery_channels() -> dict:
    return {channel: "not_configured" for channel in DELIVERY_CHANNELS}


def _normalize_notification(notification: dict) -> dict:
    notification["status"] = _normalize_status(notification.get("status") or "pending") or "pending"
    notification.setdefault("reminder_count", 0)
    notification.setdefault("last_reminded_at", "")
    notification.setdefault("last_reminded_by", "")
    notification.setdefault("reminder_history", [])
    delivery_channels = notification.get("delivery_channels")
    if not isinstance(delivery_channels, dict):
        delivery_channels = {}
    normalized_channels = _default_delivery_channels()
    normalized_channels.update(delivery_channels)
    notification["delivery_channels"] = normalized_channels
    return notification


def _safe_id(value: str, field: str) -> str:
    if not SAFE_ID_RE.match(value or ""):
        raise ValueError("%s is invalid" % field)
    return value


def _application_context(report_id: str, application_file: Optional[Path]) -> dict:
    if not report_id:
        return {"application_id": "", "root_report_id": ""}
    try:
        application = get_application_by_report_id(report_id, application_file=application_file)
    except (FileNotFoundError, ValueError):
        return {"application_id": "", "root_report_id": ""}
    return {
        "application_id": application.get("application_id") or "",
        "root_report_id": application.get("root_report_id") or "",
    }


def _base_notification(
    source_key: str,
    notification_type: str,
    title: str,
    detail: str,
    severity: str,
    created_at: str,
    report_id: str = "",
    task_id: str = "",
    application_id: str = "",
    root_report_id: str = "",
    assignee_role: str = "",
    assignee_role_code: str = "",
    source_event_id: str = "",
    metadata: Optional[dict] = None,
) -> dict:
    return {
        "source_key": source_key,
        "source_event_id": source_event_id or "",
        "type": notification_type,
        "title": title,
        "detail": detail or "",
        "severity": severity,
        "assignee_role": assignee_role or "",
        "assignee_role_code": assignee_role_code or "",
        "application_id": application_id or "",
        "root_report_id": root_report_id or "",
        "report_id": report_id or "",
        "task_id": task_id or "",
        "status": "pending",
        "read_at": "",
        "read_by": "",
        "reminder_count": 0,
        "last_reminded_at": "",
        "last_reminded_by": "",
        "reminder_history": [],
        "closed_at": "",
        "closed_by": "",
        "delivery_channels": _default_delivery_channels(),
        "created_at": created_at or _now_text(),
        "updated_at": created_at or _now_text(),
        "metadata": dict(metadata or {}),
    }


def _task_overdue_notification(task: dict, application_file: Optional[Path]) -> dict:
    context = _application_context(task.get("report_id") or "", application_file)
    return _base_notification(
        source_key="task_overdue:%s" % (task.get("id") or ""),
        notification_type="task_overdue",
        title="待办已超时",
        detail="%s 已超过截止时间 %s" % (task.get("title") or task.get("task_type") or "-", task.get("due_at") or "-"),
        severity="high",
        created_at=task.get("updated_at") or task.get("due_at") or task.get("created_at") or _now_text(),
        report_id=task.get("report_id") or "",
        task_id=task.get("id") or "",
        assignee_role=task.get("assignee_role") or "",
        assignee_role_code=task_required_role(task),
        metadata={
            "task_type": task.get("task_type") or "",
            "due_at": task.get("due_at") or "",
            "customer_name": task.get("customer_name") or "",
        },
        **context,
    )


def _event_role_code(event: dict) -> str:
    metadata = event.get("metadata") or {}
    return metadata.get("expected_role") or metadata.get("submitted_role") or ""


def _event_role_label(event: dict) -> str:
    metadata = event.get("metadata") or {}
    return metadata.get("expected_role_label") or metadata.get("submitted_role_label") or ""


def _event_notification(event: dict) -> Optional[dict]:
    mapping = EVENT_NOTIFICATION_TYPES.get(event.get("event_type") or "")
    if not mapping:
        return None
    notification_type, severity = mapping
    event_type = event.get("event_type") or ""
    task_id = event.get("task_id") or ""
    source_key = "%s:%s" % (event_type, event.get("id") or task_id or event.get("created_at") or "")
    return _base_notification(
        source_key=source_key,
        notification_type=notification_type,
        title=event.get("title") or event_type,
        detail=event.get("detail") or "",
        severity=severity,
        created_at=event.get("created_at") or _now_text(),
        report_id=event.get("report_id") or "",
        task_id=task_id,
        application_id=event.get("application_id") or "",
        root_report_id=event.get("root_report_id") or "",
        assignee_role=_event_role_label(event),
        assignee_role_code=_event_role_code(event),
        source_event_id=event.get("id") or "",
        metadata=event.get("metadata") or {},
    )


def _record_notification_audit(
    notification: dict,
    event_type: str,
    title: str,
    actor: str = "system",
    audit_file: Optional[Path] = None,
    event_key: str = "",
) -> None:
    audit_file = Path(audit_file) if audit_file else get_audit_file()
    append_audit_event(
        event_type=event_type,
        title=title,
        detail=notification.get("detail") or notification.get("title") or "",
        application_id=notification.get("application_id") or "",
        root_report_id=notification.get("root_report_id") or "",
        report_id=notification.get("report_id") or "",
        task_id=notification.get("task_id") or "",
        actor=actor or "system",
        after_status=notification.get("status") or "",
        metadata={
            "notification_id": notification.get("id") or "",
            "notification_type": notification.get("type") or "",
            "source_key": notification.get("source_key") or "",
            "reminder_count": notification.get("reminder_count") or 0,
        },
        audit_file=audit_file,
        event_key=event_key,
    )


def _merge_notifications(existing: list[dict], generated: list[dict]) -> tuple[list[dict], list[dict]]:
    existing = [_normalize_notification(item) for item in existing]
    by_source = {item.get("source_key") or item.get("id"): item for item in existing}
    merged = list(existing)
    created = []
    for item in generated:
        item = _normalize_notification(item)
        source_key = item.get("source_key") or ""
        if source_key in by_source:
            current = by_source[source_key]
            for key in [
                "title",
                "detail",
                "severity",
                "assignee_role",
                "assignee_role_code",
                "application_id",
                "root_report_id",
                "report_id",
                "task_id",
                "metadata",
            ]:
                current[key] = item.get(key)
            _normalize_notification(current)
            continue
        item["id"] = _new_notification_id(merged)
        merged.append(item)
        by_source[source_key] = item
        created.append(item)
    return merged, created


def _apply_reminder_events(notifications: list[dict], events: list[dict], audit_file: Optional[Path]) -> None:
    overdue_by_task = {
        item.get("task_id") or "": item
        for item in notifications
        if item.get("type") == "task_overdue" and item.get("task_id")
    }
    for event in events:
        if event.get("event_type") != "task_reminded":
            continue
        task_id = event.get("task_id") or ""
        notification = overdue_by_task.get(task_id)
        if not notification:
            continue
        notification = _normalize_notification(notification)
        marker = event.get("id") or event.get("event_key") or event.get("created_at") or ""
        history = notification.get("reminder_history") or []
        if any(item.get("source_event_id") == marker for item in history):
            continue
        metadata = event.get("metadata") or {}
        reminded_at = event.get("created_at") or _now_text()
        reminded_by = event.get("actor") or "system"
        history.append(
            {
                "source_event_id": marker,
                "reminded_at": reminded_at,
                "reminded_by": reminded_by,
                "comment": metadata.get("comment") or event.get("detail") or "",
            }
        )
        notification["reminder_history"] = history
        notification["reminder_count"] = len(history)
        notification["last_reminded_at"] = reminded_at
        notification["last_reminded_by"] = reminded_by
        if notification.get("status") != "closed":
            notification["status"] = "reminded"
        notification["updated_at"] = reminded_at
        _record_notification_audit(
            notification,
            event_type="notification_reminded",
            title="通知已催办",
            actor=reminded_by,
            audit_file=audit_file,
            event_key="notification_reminded:%s:%s" % (notification.get("id") or "", marker),
        )


def sync_notifications(
    notification_file: Optional[Path] = None,
    task_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
    now: Optional[str] = None,
) -> list[dict]:
    notification_file = Path(notification_file) if notification_file else get_notification_file()
    task_file = Path(task_file) if task_file else get_task_file()
    audit_file = Path(audit_file) if audit_file else get_audit_file()
    application_file = Path(application_file) if application_file else None

    generated = [
        _task_overdue_notification(task, application_file)
        for task in list_agent_tasks(task_file=task_file, audit_file=audit_file, now=now)
        if task.get("status") == "overdue"
    ]
    audit_events = list_audit_events(audit_file=audit_file)
    for event in audit_events:
        notification = _event_notification(event)
        if notification:
            generated.append(notification)

    notifications, created = _merge_notifications(_read_notifications(notification_file), generated)
    for notification in created:
        _record_notification_audit(
            notification,
            event_type="notification_created",
            title="通知已创建",
            audit_file=audit_file,
            event_key="notification_created:%s" % (notification.get("source_key") or notification.get("id") or ""),
        )
    _apply_reminder_events(notifications, audit_events, audit_file)
    _write_notifications(notifications, notification_file)
    return notifications


def _filter_by_role(notifications: list[dict], reviewer_role: Optional[str]) -> list[dict]:
    reviewer_role = str(reviewer_role or "").strip()
    if not reviewer_role:
        return notifications
    return [
        item for item in notifications
        if not item.get("assignee_role_code") or item.get("assignee_role_code") == reviewer_role
    ]


def list_notifications(
    status: Optional[str] = None,
    reviewer_role: Optional[str] = None,
    notification_file: Optional[Path] = None,
    task_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
    now: Optional[str] = None,
) -> list[dict]:
    status = _normalize_status(status or "")
    if status and status not in NOTIFICATION_STATUSES:
        raise ValueError("status is invalid")
    notifications = sync_notifications(
        notification_file=notification_file,
        task_file=task_file,
        application_file=application_file,
        audit_file=audit_file,
        now=now,
    )
    if status:
        notifications = [item for item in notifications if item.get("status") == status]
    notifications = _filter_by_role(notifications, reviewer_role)
    return sorted(notifications, key=lambda item: (item.get("created_at") or "", item.get("id") or ""), reverse=True)


def _update_notification(notification_id: str, updater, notification_file: Optional[Path] = None) -> dict:
    _safe_id(notification_id, "notification_id")
    notification_file = Path(notification_file) if notification_file else get_notification_file()
    notifications = _read_notifications(notification_file)
    for notification in notifications:
        if notification.get("id") == notification_id:
            _normalize_notification(notification)
            updater(notification)
            _normalize_notification(notification)
            notification["updated_at"] = _now_text()
            _write_notifications(notifications, notification_file)
            return notification
    raise FileNotFoundError("notification not found")


def mark_notification_read(
    notification_id: str,
    actor: str,
    notification_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    def updater(notification: dict) -> None:
        if notification.get("status") == "closed":
            return
        if notification.get("status") == "pending":
            notification["status"] = "read"
        notification["read_at"] = notification.get("read_at") or _now_text()
        notification["read_by"] = actor or "system"

    notification = _update_notification(notification_id, updater, notification_file)
    _record_notification_audit(
        notification,
        event_type="notification_read",
        title="通知已读",
        actor=actor or "system",
        audit_file=audit_file,
        event_key="notification_read:%s" % (notification.get("id") or ""),
    )
    return notification


def close_notification(
    notification_id: str,
    actor: str,
    notification_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    def updater(notification: dict) -> None:
        notification["status"] = "closed"
        notification["closed_at"] = notification.get("closed_at") or _now_text()
        notification["closed_by"] = actor or "system"
        if not notification.get("read_at"):
            notification["read_at"] = notification["closed_at"]
            notification["read_by"] = actor or "system"

    notification = _update_notification(notification_id, updater, notification_file)
    _record_notification_audit(
        notification,
        event_type="notification_closed",
        title="通知已关闭",
        actor=actor or "system",
        audit_file=audit_file,
        event_key="notification_closed:%s" % (notification.get("id") or ""),
    )
    return notification
