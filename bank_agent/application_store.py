from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.audit_store import append_audit_event
from bank_agent.db import (
    get_database_file,
    is_database_file,
    migrate_json_directory_records_once,
    migrate_json_records_once,
    read_json_records,
    write_json_records,
)
from bank_agent.report_store import DEFAULT_REPORT_DIR, get_report_dir
from bank_agent.review_store import get_review_file, list_manual_reviews
from bank_agent.task_store import get_task_file, list_agent_tasks


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APPLICATION_FILE = ROOT / "data" / "applications.json"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

APPLICATION_STATUSES = {
    "draft",
    "submitted",
    "waiting_documents",
    "document_verification",
    "manual_review_required",
    "approved",
    "rejected",
    "withdrawn",
    "archived",
}

TERMINAL_APPLICATION_STATUSES = {"approved", "rejected", "withdrawn", "archived"}

STATUS_LABELS = {
    "draft": "草稿",
    "submitted": "已提交",
    "waiting_documents": "待补材料",
    "document_verification": "材料核验中",
    "manual_review_required": "待人工复核",
    "approved": "已通过",
    "rejected": "已拒绝",
    "withdrawn": "已撤回",
    "archived": "已归档",
}


def get_application_file() -> Path:
    configured = os.environ.get("BANK_AGENT_APPLICATION_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _application_id(root_report_id: str) -> str:
    if not SAFE_ID_RE.match(root_report_id or ""):
        raise ValueError("invalid root report id")
    return "application-%s" % root_report_id


def _read_applications(application_file: Path) -> list[dict]:
    if is_database_file(application_file):
        if Path(application_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("applications", DEFAULT_APPLICATION_FILE, application_file, "application_id")
        return read_json_records("applications", application_file)
    if not application_file.exists():
        return []
    try:
        data = json.loads(application_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_applications(applications: list[dict], application_file: Path) -> None:
    if is_database_file(application_file):
        write_json_records("applications", applications, application_file, "application_id")
        return
    application_file.parent.mkdir(parents=True, exist_ok=True)
    application_file.write_text(json.dumps(applications, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_reports(report_dir: Path) -> list[dict]:
    if is_database_file(report_dir):
        if Path(report_dir).resolve() == get_database_file().resolve():
            migrate_json_directory_records_once("reports", DEFAULT_REPORT_DIR, report_dir, "id")
        return sorted(read_json_records("reports", report_dir), key=lambda item: (item.get("created_at") or "", item.get("id") or ""))
    if not report_dir.exists():
        return []
    reports = []
    for path in report_dir.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and record.get("id"):
            reports.append(record)
    return sorted(reports, key=lambda item: (item.get("created_at") or "", item.get("id") or ""))


def _source_report_id(report: dict) -> str:
    return ((report.get("input") or {}).get("source_report_id") or "").strip()


def _find_application_index(applications: list[dict], report_id: str) -> Optional[int]:
    for index, application in enumerate(applications):
        if application.get("root_report_id") == report_id:
            return index
        if report_id in (application.get("report_ids") or []):
            return index
    return None


def _decision_status(report: dict) -> str:
    decision = ((report.get("result") or {}).get("agent_decision") or {})
    status = decision.get("application_status") or ""
    if status == "auto_pass":
        return "approved"
    if status in APPLICATION_STATUSES:
        return status
    return "submitted"


def _status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status or "-")


def _risk(report: dict) -> dict:
    return (report.get("result") or {}).get("risk_result") or {}


def _customer(report: dict) -> dict:
    return (report.get("input") or {}).get("customer") or (report.get("result") or {}).get("customer") or {}


def _owner(report: dict, existing: Optional[dict]) -> dict:
    source = report.get("input") or {}
    return {
        "owner_user_id": source.get("owner_user_id") or source.get("customer_manager_id") or (existing or {}).get("owner_user_id") or "",
        "owner_name": source.get("owner_name") or source.get("customer_manager_name") or (existing or {}).get("owner_name") or "",
        "department_id": source.get("department_id") or (existing or {}).get("department_id") or "",
        "department_name": source.get("department_name") or (existing or {}).get("department_name") or "",
        "branch_id": source.get("branch_id") or (existing or {}).get("branch_id") or "",
        "branch_name": source.get("branch_name") or (existing or {}).get("branch_name") or "",
    }


def _loan(report: dict) -> dict:
    return (report.get("input") or {}).get("loan") or {}


def _task_title(task: Optional[dict]) -> str:
    return (task or {}).get("title") or ""


def _task_assignee(task: Optional[dict], existing: Optional[dict]) -> str:
    if task and task.get("task_type") == "manual_review":
        return task.get("assignee_role") or ""
    return (existing or {}).get("assigned_reviewer") or ""


def _read_tasks(task_file: Path) -> list[dict]:
    if not task_file.exists():
        return []
    try:
        data = json.loads(task_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _task_by_id(task_id: str, task_file: Path) -> Optional[dict]:
    if not task_id:
        return None
    for task in _read_tasks(task_file):
        if task.get("id") == task_id:
            return task
    return None


def _workflow_action(code: str, label: str, target: str, **metadata) -> dict:
    return dict({"code": code, "label": label, "target": target}, **metadata)


def _workflow_actions(application: dict, task: Optional[dict]) -> list[dict]:
    actions = []
    report_id = application.get("current_report_id") or ""
    if report_id:
        actions.append(_workflow_action("open_report", "查看当前报告", "report", report_id=report_id))
        actions.append(_workflow_action("decision_replay", "决策回放", "decision_replay", report_id=report_id))
    if not task:
        return actions
    if task.get("task_type") == "document_request":
        actions.append(_workflow_action("upload_documents", "补充材料", "task", task_id=task.get("id") or ""))
    elif task.get("task_type") == "manual_review":
        actions.append(_workflow_action("manual_review", "人工复核", "task", task_id=task.get("id") or ""))
    return actions


def _recommended_action(application: dict, task: Optional[dict]) -> str:
    if task and task.get("task_type") == "document_request":
        return task.get("next_action") or "请客户经理补充申请材料后重新提交初审"
    if task and task.get("task_type") == "manual_review":
        return task.get("next_action") or "请%s完成人工复核" % (task.get("assignee_role") or "当前处理人")
    status = application.get("current_status") or ""
    if status == "approved":
        return "申请已通过，当前无待办"
    if status == "rejected":
        return "申请已拒绝，当前无待办"
    if status in TERMINAL_APPLICATION_STATUSES:
        return "%s，当前无待办" % (_status_label(status) or "申请已结束")
    return "当前无开放待办"


def _workflow_summary(application: dict, task: Optional[dict]) -> dict:
    task_status = (task or {}).get("status") or ""
    has_actionable_task = bool(task and task_status in ("open", "overdue"))
    current_node = (task or {}).get("title") if has_actionable_task else ""
    current_node = current_node or application.get("current_status_label") or application.get("current_status") or "-"
    blocked_at = current_node if has_actionable_task else ""
    next_owner = (task or {}).get("assignee_role") if has_actionable_task else ""
    return {
        "current_node": current_node,
        "current_status": application.get("current_status") or "",
        "current_status_label": application.get("current_status_label") or _status_label(application.get("current_status") or ""),
        "next_owner": next_owner or "无",
        "task_id": (task or {}).get("id") if has_actionable_task else "",
        "task_type": (task or {}).get("task_type") if has_actionable_task else "",
        "task_status": task_status,
        "due_at": (task or {}).get("due_at") if has_actionable_task else "",
        "dispatch_reason": (task or {}).get("dispatch_reason") if has_actionable_task else "",
        "blocked_at": blocked_at,
        "recommended_action": _recommended_action(application, task if has_actionable_task else None),
        "available_actions": _workflow_actions(application, task if has_actionable_task else None),
    }


def _enrich_application(application: dict, task_file: Optional[Path]) -> dict:
    enriched = dict(application)
    task = _task_by_id(enriched.get("current_task_id") or "", task_file) if task_file else None
    enriched["current_task"] = task or {}
    enriched["workflow_summary"] = _workflow_summary(enriched, task)
    return enriched


def _merge_report_ids(existing_ids: list[str], *new_ids: str) -> list[str]:
    report_ids = list(existing_ids or [])
    for report_id in new_ids:
        if report_id and report_id not in report_ids:
            report_ids.append(report_id)
    return report_ids


def _audit_application_context(application: dict) -> dict:
    return {
        "application_id": application.get("application_id") or "",
        "root_report_id": application.get("root_report_id") or "",
    }


def _record_report_audit_events(
    application: dict,
    report: dict,
    task: Optional[dict],
    previous_status: str,
    was_created: bool,
    audit_file: Optional[Path],
) -> None:
    if not audit_file:
        return
    context = _audit_application_context(application)
    report_id = report.get("id") or ""
    if was_created:
        append_audit_event(
            event_type="application_created",
            title="创建申请单",
            detail="客户：%s" % (application.get("customer_name") or "-"),
            after_status=application.get("current_status") or "",
            audit_file=audit_file,
            event_key="application_created:%s" % application.get("application_id"),
            **context,
        )
    append_audit_event(
        event_type="report_created",
        title="生成贷款初审报告",
        detail="风险等级：%s；处理建议：%s" % (
            application.get("current_risk_level") or "-",
            application.get("current_recommendation") or "-",
        ),
        report_id=report_id,
        after_status=application.get("current_status") or "",
        audit_file=audit_file,
        event_key="report_created:%s" % report_id,
        **context,
    )
    if task:
        append_audit_event(
            event_type="task_created",
            title="生成待办",
            detail=task.get("title") or task.get("task_type") or "",
            report_id=report_id,
            task_id=task.get("id") or "",
            after_status=application.get("current_status") or "",
            audit_file=audit_file,
            event_key="task_created:%s" % (task.get("id") or ""),
            **context,
        )
    current_status = application.get("current_status") or ""
    if was_created or previous_status != current_status:
        append_audit_event(
            event_type="status_changed",
            title="申请状态变化",
            detail="%s -> %s" % (_status_label(previous_status) if previous_status else "-", _status_label(current_status)),
            report_id=report_id,
            task_id=(task or {}).get("id") or "",
            before_status=previous_status,
            after_status=current_status,
            audit_file=audit_file,
            event_key="status_changed:%s:%s:%s:%s" % (
                application.get("application_id"),
                report_id,
                previous_status,
                current_status,
            ),
            **context,
        )


def _record_manual_review_audit_events(
    application: dict,
    review: dict,
    next_task: Optional[dict],
    previous_status: str,
    audit_file: Optional[Path],
) -> None:
    if not audit_file:
        return
    context = _audit_application_context(application)
    review_id = review.get("id") or ""
    report_id = review.get("report_id") or ""
    append_audit_event(
        event_type="manual_review_completed",
        title="完成人工复核",
        detail="%s：%s" % (review.get("decision_label") or review.get("decision") or "-", review.get("comment") or "-"),
        report_id=report_id,
        task_id=review.get("task_id") or "",
        actor=review.get("reviewer") or "system",
        after_status=application.get("current_status") or "",
        metadata={
            "review_id": review_id,
            "requested_documents": review.get("requested_documents") or [],
            "structured_opinion": review.get("structured_opinion") or {},
            "structured_summary": review.get("structured_summary") or [],
        },
        audit_file=audit_file,
        event_key="manual_review_completed:%s" % review_id,
        **context,
    )
    if next_task:
        append_audit_event(
            event_type="task_created",
            title="生成待办",
            detail=next_task.get("title") or next_task.get("task_type") or "",
            report_id=next_task.get("report_id") or report_id,
            task_id=next_task.get("id") or "",
            after_status=application.get("current_status") or "",
            audit_file=audit_file,
            event_key="task_created:%s" % (next_task.get("id") or ""),
            **context,
        )
    current_status = application.get("current_status") or ""
    if previous_status != current_status:
        append_audit_event(
            event_type="status_changed",
            title="申请状态变化",
            detail="%s -> %s" % (_status_label(previous_status), _status_label(current_status)),
            report_id=report_id,
            task_id=review.get("task_id") or "",
            actor=review.get("reviewer") or "system",
            before_status=previous_status,
            after_status=current_status,
            metadata={"review_id": review_id},
            audit_file=audit_file,
            event_key="status_changed:%s:%s:%s:%s" % (
                application.get("application_id"),
                review_id,
                previous_status,
                current_status,
            ),
            **context,
        )


def _application_from_report(
    report: dict,
    existing: Optional[dict],
    task: Optional[dict],
    updated_at: Optional[str] = None,
) -> dict:
    report_id = report.get("id") or ""
    source_report_id = _source_report_id(report)
    root_report_id = (existing or {}).get("root_report_id") or source_report_id or report_id
    status = _decision_status(report)
    customer = _customer(report)
    loan = _loan(report)
    risk = _risk(report)
    owner = _owner(report, existing)
    created_at = (existing or {}).get("created_at") or report.get("created_at") or _now_text()

    return {
        "application_id": (existing or {}).get("application_id") or _application_id(root_report_id),
        "root_report_id": root_report_id,
        "report_ids": _merge_report_ids((existing or {}).get("report_ids") or [], source_report_id, report_id),
        "customer_id": customer.get("customer_id") or customer.get("id") or (existing or {}).get("customer_id") or "",
        "customer_name": report.get("customer_name") or customer.get("name") or (existing or {}).get("customer_name") or "",
        "owner_user_id": owner["owner_user_id"],
        "owner_name": owner["owner_name"],
        "department_id": owner["department_id"],
        "department_name": owner["department_name"],
        "branch_id": owner["branch_id"],
        "branch_name": owner["branch_name"],
        "loan_type": (report.get("input") or {}).get("loan_type") or (existing or {}).get("loan_type") or "",
        "loan_amount": loan.get("amount") or (existing or {}).get("loan_amount") or 0,
        "current_report_id": report_id,
        "current_task_id": (task or {}).get("id") or "",
        "current_task_title": _task_title(task),
        "current_status": status,
        "current_status_label": _status_label(status),
        "current_risk_level": report.get("risk_level") or risk.get("risk_level") or "",
        "current_recommendation": report.get("recommendation") or risk.get("recommendation") or "",
        "assigned_reviewer": _task_assignee(task, existing),
        "last_review_id": (existing or {}).get("last_review_id") or "",
        "created_at": created_at,
        "updated_at": updated_at or _now_text(),
    }


def upsert_application_from_report(
    report: dict,
    task: Optional[dict] = None,
    application_file: Optional[Path] = None,
    updated_at: Optional[str] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    application_file = Path(application_file) if application_file else get_application_file()
    report_id = report.get("id") or ""
    if not SAFE_ID_RE.match(report_id):
        raise ValueError("invalid report id")

    applications = _read_applications(application_file)
    source_report_id = _source_report_id(report)
    index = _find_application_index(applications, report_id)
    if index is None and source_report_id:
        index = _find_application_index(applications, source_report_id)

    existing = applications[index] if index is not None else None
    previous_status = (existing or {}).get("current_status") or ""
    application = _application_from_report(report, existing, task, updated_at=updated_at)
    if index is None:
        applications.append(application)
    else:
        applications[index] = application
    _write_applications(applications, application_file)
    _record_report_audit_events(application, report, task, previous_status, index is None, audit_file)
    return application


def update_application_from_manual_review(
    review: dict,
    next_task: Optional[dict] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> Optional[dict]:
    application_file = Path(application_file) if application_file else get_application_file()
    report_id = review.get("report_id") or ""
    if not SAFE_ID_RE.match(report_id):
        raise ValueError("invalid report id")

    applications = _read_applications(application_file)
    index = _find_application_index(applications, report_id)
    if index is None:
        return None

    application = dict(applications[index])
    previous_status = application.get("current_status") or ""
    decision = review.get("decision") or ""
    if next_task and next_task.get("task_type") == "manual_review":
        status = "manual_review_required"
    elif decision == "request_documents":
        status = "waiting_documents"
    else:
        status = decision
    if status not in APPLICATION_STATUSES:
        status = application.get("current_status") or "submitted"

    application["current_status"] = status
    application["current_status_label"] = _status_label(status)
    application["current_report_id"] = report_id
    application["current_task_id"] = (next_task or {}).get("id") or ""
    application["current_task_title"] = _task_title(next_task)
    application["assigned_reviewer"] = (next_task or {}).get("assignee_role") or review.get("reviewer") or application.get("assigned_reviewer") or ""
    application["last_review_id"] = review.get("id") or ""
    application["updated_at"] = review.get("created_at") or _now_text()
    applications[index] = application
    _write_applications(applications, application_file)
    _record_manual_review_audit_events(application, review, next_task, previous_status, audit_file)
    return application


def list_applications(status: Optional[str] = None, application_file: Optional[Path] = None) -> list[dict]:
    application_file = Path(application_file) if application_file else get_application_file()
    if status and status not in APPLICATION_STATUSES:
        raise ValueError("status is invalid")
    applications = _read_applications(application_file)
    if status:
        applications = [item for item in applications if item.get("current_status") == status]
    return sorted(applications, key=lambda item: (item.get("updated_at") or "", item.get("application_id") or ""), reverse=True)


def get_application(
    application_id: str,
    application_file: Optional[Path] = None,
    task_file: Optional[Path] = None,
) -> dict:
    if not SAFE_ID_RE.match(application_id or ""):
        raise ValueError("invalid application id")
    application_file = Path(application_file) if application_file else get_application_file()
    task_file = Path(task_file) if task_file else get_task_file()
    for application in _read_applications(application_file):
        if application.get("application_id") == application_id:
            return _enrich_application(application, task_file)
    raise FileNotFoundError("application not found")


def get_application_by_report_id(report_id: str, application_file: Optional[Path] = None) -> dict:
    if not SAFE_ID_RE.match(report_id or ""):
        raise ValueError("invalid report id")
    application_file = Path(application_file) if application_file else get_application_file()
    for application in _read_applications(application_file):
        if application.get("root_report_id") == report_id or report_id in (application.get("report_ids") or []):
            return application
    raise FileNotFoundError("application not found")


def _task_by_report(tasks: list[dict], report_id: str) -> Optional[dict]:
    matches = [task for task in tasks if task.get("report_id") == report_id]
    if not matches:
        return None
    open_matches = [task for task in matches if task.get("status") == "open"]
    source = open_matches or matches
    return sorted(source, key=lambda item: (item.get("created_at") or "", item.get("id") or ""))[-1]


def _next_task_for_review(tasks: list[dict], review_id: str) -> Optional[dict]:
    for task in tasks:
        if task.get("source_review_id") == review_id:
            return task
    return None


def sync_applications_from_reports(
    report_dir: Optional[Path] = None,
    task_file: Optional[Path] = None,
    review_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
) -> list[dict]:
    report_dir = Path(report_dir) if report_dir else get_report_dir()
    task_file = Path(task_file) if task_file else get_task_file()
    review_file = Path(review_file) if review_file else get_review_file()
    application_file = Path(application_file) if application_file else get_application_file()

    tasks = list_agent_tasks(task_file=task_file)
    for report in _read_reports(report_dir):
        if report.get("type") != "loan_review":
            continue
        upsert_application_from_report(
            report,
            task=_task_by_report(tasks, report.get("id") or ""),
            application_file=application_file,
            updated_at=report.get("created_at") or _now_text(),
        )

    reviews = sorted(list_manual_reviews(review_file=review_file), key=lambda item: (item.get("created_at") or "", item.get("id") or ""))
    for review in reviews:
        update_application_from_manual_review(
            review,
            next_task=_next_task_for_review(tasks, review.get("id") or ""),
            application_file=application_file,
        )

    return list_applications(application_file=application_file)
