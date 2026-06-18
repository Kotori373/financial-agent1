from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from bank_agent.audit_store import append_audit_event
from bank_agent.approval_flow import ROLE_LABELS
from bank_agent.approval_flow import current_approval_step
from bank_agent.db import get_database_file, is_database_file, migrate_json_records_once, read_json_records, write_json_records
from bank_agent.decision_engine import DOCUMENT_LABELS
from bank_agent.permission_matrix import task_required_role
from bank_agent.role_responsibilities import explain_task_dispatch


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TASK_FILE = ROOT / "data" / "agent_tasks.json"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
TASK_STATUSES = {"open", "overdue", "done"}
ACTIONABLE_APPLICATION_STATUSES = {"waiting_documents", "manual_review_required"}


def get_task_file() -> Path:
    configured = os.environ.get("BANK_AGENT_TASK_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _parse_time(value: str) -> datetime:
    try:
        return datetime.fromisoformat(str(value or ""))
    except ValueError:
        return datetime.now().replace(microsecond=0)


def _time_text(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat()


def _add_business_days(start: datetime, days: int) -> datetime:
    due = start
    remaining = max(int(days or 0), 0)
    while remaining > 0:
        due += timedelta(days=1)
        if due.weekday() < 5:
            remaining -= 1
    return due


def _due_at(created_at: str, due_in_business_days: int) -> str:
    return _time_text(_add_business_days(_parse_time(created_at), due_in_business_days))


def _task_id_for_report(report_id: str) -> str:
    if not SAFE_ID_RE.match(report_id or ""):
        raise ValueError("invalid report id")
    return "agent-task-%s" % report_id


def _read_tasks(task_file: Path) -> list[dict]:
    if is_database_file(task_file):
        if Path(task_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("agent_tasks", DEFAULT_TASK_FILE, task_file, "id")
        return read_json_records("agent_tasks", task_file)
    if not task_file.exists():
        return []
    try:
        data = json.loads(task_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_tasks(tasks: list[dict], task_file: Path) -> None:
    if is_database_file(task_file):
        write_json_records("agent_tasks", tasks, task_file, "id")
        return
    task_file.parent.mkdir(parents=True, exist_ok=True)
    task_file.write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")


def _record_task_overdue(task: dict, audit_file: Optional[Path]) -> None:
    if not audit_file:
        return
    append_audit_event(
        event_type="task_overdue",
        title="待办已超时",
        detail="%s 已超过截止时间 %s" % (task.get("title") or task.get("task_type") or "-", task.get("due_at") or "-"),
        report_id=task.get("report_id") or "",
        task_id=task.get("id") or "",
        actor="system",
        before_status="open",
        after_status="overdue",
        metadata={
            "task_type": task.get("task_type") or "",
            "due_at": task.get("due_at") or "",
            "due_in_business_days": task.get("due_in_business_days") or 0,
        },
        created_at=task.get("updated_at") or "",
        audit_file=audit_file,
        event_key="task_overdue:%s" % (task.get("id") or ""),
    )


def _refresh_sla(tasks: list[dict], task_file: Path, audit_file: Optional[Path], now: Optional[str]) -> list[dict]:
    now_value = _parse_time(now) if now else datetime.now().replace(microsecond=0)
    changed = False
    for task in tasks:
        created_at = task.get("created_at") or _now_text()
        due_days = int(task.get("due_in_business_days") or 2)
        if not task.get("due_at"):
            task["due_at"] = _due_at(created_at, due_days)
            changed = True
        if task.get("status") == "open" and _parse_time(task.get("due_at")) < now_value:
            task["status"] = "overdue"
            task["status_label"] = "已超时"
            task["updated_at"] = _time_text(now_value)
            changed = True
            _record_task_overdue(task, audit_file)
    if changed:
        _write_tasks(tasks, task_file)
    return tasks


def _task_type(decision: dict) -> str:
    if decision.get("application_status") == "waiting_documents":
        return "document_request"
    return "manual_review"


def _task_title(decision: dict) -> str:
    if decision.get("application_status") == "waiting_documents":
        return "补充申请材料"
    review_task = decision.get("review_task") or {}
    return review_task.get("title") or "贷款初审人工复核"


def _document_item(code: str) -> dict:
    label = DOCUMENT_LABELS.get(code, code)
    return {
        "code": code,
        "label": label,
        "message": "请补充%s" % label,
    }


def _build_task(record: dict) -> Optional[dict]:
    result = record.get("result") or {}
    decision = result.get("agent_decision") or {}
    application_status = decision.get("application_status")
    if application_status not in ACTIONABLE_APPLICATION_STATUSES:
        return None

    risk = result.get("risk_result") or {}
    review_task = decision.get("review_task") or {}
    approval_flow = review_task.get("approval_flow") or decision.get("approval_flow") or {}
    approval_step = current_approval_step(approval_flow) or {}
    now = _now_text()
    due_days = approval_step.get("due_in_business_days") or review_task.get("due_in_business_days") or 2
    task = {
        "id": _task_id_for_report(record.get("id")),
        "report_id": record.get("id"),
        "report_type": record.get("type"),
        "created_at": record.get("created_at") or now,
        "updated_at": now,
        "status": "open",
        "task_type": _task_type(decision),
        "title": _task_title(decision),
        "customer_name": record.get("customer_name") or (result.get("customer") or {}).get("name") or "",
        "risk_level": record.get("risk_level") or risk.get("risk_level") or "",
        "recommendation": record.get("recommendation") or risk.get("recommendation") or "",
        "application_status": application_status,
        "status_label": decision.get("status_label") or application_status,
        "next_action": decision.get("next_action") or "",
        "requested_documents": decision.get("requested_documents") or [],
        "follow_up_questions": decision.get("follow_up_questions") or [],
        "assignee_role": approval_step.get("role_label") or review_task.get("assignee_role") or "客户经理",
        "due_in_business_days": due_days,
        "due_at": _due_at(record.get("created_at") or now, due_days),
        "priority": approval_step.get("priority") or review_task.get("priority") or "normal",
        "review_reasons": review_task.get("reasons") or risk.get("triggered_rules") or [],
        "approval_flow": approval_flow,
        "approval_step_id": approval_step.get("id") or review_task.get("approval_step_id") or "",
        "approval_step_order": approval_step.get("order") or "",
        "approval_role": approval_step.get("role") or "",
    }
    task["dispatch_explanation"] = explain_task_dispatch(task)
    task["dispatch_reason"] = task["dispatch_explanation"]["summary"]
    return task


def create_agent_task_from_report(record: dict, task_file: Optional[Path] = None) -> Optional[dict]:
    task_file = Path(task_file) if task_file else get_task_file()
    task = _build_task(record)
    if not task:
        return None

    tasks = _read_tasks(task_file)
    for index, existing in enumerate(tasks):
        if existing.get("id") == task["id"]:
            task["status"] = existing.get("status") or "open"
            task["created_at"] = existing.get("created_at") or task["created_at"]
            tasks[index] = task
            _write_tasks(tasks, task_file)
            return task

    tasks.append(task)
    _write_tasks(tasks, task_file)
    return task


def _task_reviewer_role(task: dict) -> str:
    return task_required_role(task)


def list_agent_tasks(
    status: Optional[str] = None,
    reviewer_role: Optional[str] = None,
    task_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
    now: Optional[str] = None,
) -> list[dict]:
    task_file = Path(task_file) if task_file else get_task_file()
    if status and status not in TASK_STATUSES:
        raise ValueError("status must be open, overdue, or done")
    if reviewer_role and reviewer_role not in ROLE_LABELS:
        raise ValueError("reviewer_role is invalid")

    tasks = _refresh_sla(_read_tasks(task_file), task_file, Path(audit_file) if audit_file else None, now)
    for task in tasks:
        if not task.get("dispatch_explanation"):
            task["dispatch_explanation"] = explain_task_dispatch(task)
        if not task.get("dispatch_reason"):
            task["dispatch_reason"] = task.get("dispatch_explanation", {}).get("summary") or ""
    if status:
        tasks = [task for task in tasks if task.get("status") == status]
    if reviewer_role:
        tasks = [task for task in tasks if _task_reviewer_role(task) == reviewer_role]
    return sorted(tasks, key=lambda item: item.get("created_at") or "", reverse=True)


def update_agent_task(task_id: str, status: str, task_file: Optional[Path] = None) -> dict:
    if not SAFE_ID_RE.match(task_id or ""):
        raise ValueError("invalid task id")
    if status not in TASK_STATUSES:
        raise ValueError("status must be open, overdue, or done")

    task_file = Path(task_file) if task_file else get_task_file()
    tasks = _read_tasks(task_file)
    for task in tasks:
        if task.get("id") == task_id:
            task["status"] = status
            task["updated_at"] = _now_text()
            _write_tasks(tasks, task_file)
            return task
    raise FileNotFoundError("agent task not found")


def create_document_request_task_from_review(
    manual_task: dict,
    review: dict,
    requested_documents: list[str],
    task_file: Optional[Path] = None,
) -> dict:
    if not requested_documents:
        raise ValueError("requested_documents must contain at least one document code")
    report_id = manual_task.get("report_id") or ""
    review_id = review.get("id") or ""
    if not SAFE_ID_RE.match(report_id):
        raise ValueError("invalid report id")
    if not SAFE_ID_RE.match(review_id):
        raise ValueError("invalid review id")

    task_file = Path(task_file) if task_file else get_task_file()
    requested = [_document_item(code) for code in requested_documents]
    now = _now_text()
    due_days = 2
    task = {
        "id": "agent-task-%s-%s" % (report_id, review_id),
        "report_id": report_id,
        "report_type": manual_task.get("report_type") or "loan_review",
        "created_at": now,
        "updated_at": now,
        "status": "open",
        "task_type": "document_request",
        "title": "人工复核退回补材料",
        "customer_name": manual_task.get("customer_name") or "",
        "risk_level": manual_task.get("risk_level") or "",
        "recommendation": manual_task.get("recommendation") or "",
        "application_status": "waiting_documents",
        "status_label": "人工复核退回补材料",
        "next_action": "请补充客户经理退回要求的材料后重新提交贷款初审",
        "requested_documents": requested,
        "follow_up_questions": [item["message"] for item in requested],
        "assignee_role": "客户经理",
        "due_in_business_days": due_days,
        "due_at": _due_at(now, due_days),
        "priority": manual_task.get("priority") or "normal",
        "review_reasons": ["人工复核退回补材料", review.get("comment") or ""],
        "source_review_id": review_id,
    }
    task["dispatch_explanation"] = explain_task_dispatch(task)
    task["dispatch_reason"] = task["dispatch_explanation"]["summary"]

    tasks = _read_tasks(task_file)
    tasks.append(task)
    _write_tasks(tasks, task_file)
    return task


def create_manual_review_task_from_approval_step(
    completed_task: dict,
    approval_flow: dict,
    source_review_id: str = "",
    task_file: Optional[Path] = None,
) -> Optional[dict]:
    approval_step = current_approval_step(approval_flow)
    if not approval_step:
        return None
    report_id = completed_task.get("report_id") or ""
    if not SAFE_ID_RE.match(report_id):
        raise ValueError("invalid report id")

    task_file = Path(task_file) if task_file else get_task_file()
    now = _now_text()
    due_days = approval_step.get("due_in_business_days") or 2
    task = {
        "id": "agent-task-%s-%s" % (report_id, approval_step.get("id")),
        "report_id": report_id,
        "report_type": completed_task.get("report_type") or "loan_review",
        "created_at": now,
        "updated_at": now,
        "status": "open",
        "task_type": "manual_review",
        "title": approval_step.get("title") or "贷款审批复核",
        "customer_name": completed_task.get("customer_name") or "",
        "risk_level": completed_task.get("risk_level") or "",
        "recommendation": completed_task.get("recommendation") or "",
        "application_status": "manual_review_required",
        "status_label": "等待%s" % (approval_step.get("role_label") or "审批"),
        "next_action": "请%s处理当前审批节点" % (approval_step.get("role_label") or "审批人"),
        "requested_documents": [],
        "follow_up_questions": [],
        "assignee_role": approval_step.get("role_label") or "",
        "due_in_business_days": due_days,
        "due_at": _due_at(now, due_days),
        "priority": approval_step.get("priority") or completed_task.get("priority") or "normal",
        "review_reasons": list(approval_flow.get("reasons") or []) + [approval_step.get("reason") or ""],
        "approval_flow": approval_flow,
        "approval_step_id": approval_step.get("id") or "",
        "approval_step_order": approval_step.get("order") or "",
        "approval_role": approval_step.get("role") or "",
        "source_review_id": source_review_id or "",
    }
    task["dispatch_explanation"] = explain_task_dispatch(task)
    task["dispatch_reason"] = task["dispatch_explanation"]["summary"]

    tasks = _read_tasks(task_file)
    for index, existing in enumerate(tasks):
        if existing.get("id") == task["id"]:
            task["status"] = existing.get("status") or "open"
            task["created_at"] = existing.get("created_at") or task["created_at"]
            tasks[index] = task
            _write_tasks(tasks, task_file)
            return task

    tasks.append(task)
    _write_tasks(tasks, task_file)
    return task
