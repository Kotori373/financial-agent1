from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from bank_agent.application_store import sync_applications_from_reports
from bank_agent.approval_flow import ROLE_LABELS
from bank_agent.report_store import get_report, list_reports
from bank_agent.task_store import list_agent_tasks


RISK_LEVELS = ["低风险", "中风险", "高风险"]
UNKNOWN_RISK_LEVEL = "未评定"


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _parse_datetime(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None


def _generated_datetime(now: Optional[str]) -> datetime:
    parsed = _parse_datetime(now or "")
    return parsed or datetime.now().replace(microsecond=0)


def _date_text(value: str) -> str:
    return str(value or "")[:10]


def _hours_between(start: str, end: str) -> float:
    start_at = _parse_datetime(start)
    end_at = _parse_datetime(end)
    if not start_at or not end_at:
        return 0
    hours = (end_at - start_at).total_seconds() / 3600
    return round(max(hours, 0), 2)


def _is_high_risk(risk_level: str) -> bool:
    return "高" in str(risk_level or "") or str(risk_level or "").lower() == "high"


def _full_loan_reports(report_dir: Optional[Path]) -> list[dict]:
    reports = []
    for summary in list_reports(report_type="loan_review", report_dir=report_dir):
        report_id = summary.get("id") or ""
        if not report_id:
            continue
        try:
            reports.append(get_report(report_id, report_dir=report_dir))
        except (FileNotFoundError, ValueError):
            continue
    return reports


def _risk_distribution(reports: list[dict]) -> dict:
    distribution = {level: 0 for level in RISK_LEVELS}
    for report in reports:
        level = report.get("risk_level") or UNKNOWN_RISK_LEVEL
        if level not in distribution:
            distribution[level] = 0
        distribution[level] += 1
    return distribution


def _application_trend_7d(applications: list[dict], generated_at: datetime) -> list[dict]:
    dates = [(generated_at.date() - timedelta(days=offset)) for offset in range(6, -1, -1)]
    counts = {item.isoformat(): 0 for item in dates}
    for application in applications:
        created_date = _date_text(application.get("created_at") or "")
        if created_date in counts:
            counts[created_date] += 1
    return [{"date": item.isoformat(), "count": counts[item.isoformat()]} for item in dates]


def _task_by_report_id(tasks: list[dict]) -> dict:
    by_report = {}
    for task in tasks:
        report_id = task.get("report_id") or ""
        if report_id and report_id not in by_report:
            by_report[report_id] = task
    return by_report


def _low_confidence_items(reports: list[dict], tasks: list[dict]) -> list[dict]:
    task_by_report = _task_by_report_id(tasks)
    items = []
    for report in reports:
        result = report.get("result") or {}
        confidence = result.get("agent_confidence") or {}
        decision = result.get("agent_decision") or {}
        if not confidence.get("low_confidence"):
            continue
        if decision.get("application_status") != "manual_review_required":
            continue
        task = task_by_report.get(report.get("id") or "") or {}
        items.append(
            {
                "report_id": report.get("id") or "",
                "task_id": task.get("id") or "",
                "created_at": report.get("created_at") or "",
                "customer_name": report.get("customer_name") or "",
                "risk_level": report.get("risk_level") or "",
                "confidence_score": confidence.get("score") or 0,
                "confidence_level": confidence.get("level") or "",
                "reasons": confidence.get("reasons") or [],
            }
        )
    return sorted(items, key=lambda item: item.get("created_at") or "", reverse=True)


def _role_backlog(tasks: list[dict]) -> list[dict]:
    label_to_role = {label: role for role, label in ROLE_LABELS.items()}
    rows = {
        role: {"role": role, "role_label": label, "open": 0, "overdue": 0, "total": 0}
        for role, label in ROLE_LABELS.items()
    }
    for task in tasks:
        if task.get("status") not in ("open", "overdue"):
            continue
        role_label = task.get("assignee_role") or "未分配"
        role = task.get("approval_role") or label_to_role.get(role_label) or role_label
        if role not in rows:
            rows[role] = {"role": role, "role_label": role_label, "open": 0, "overdue": 0, "total": 0}
        status = task.get("status") or ""
        if status in ("open", "overdue"):
            rows[role][status] += 1
            rows[role]["total"] += 1
    return sorted(
        [row for row in rows.values() if row["total"] > 0],
        key=lambda item: (-item["total"], item["role_label"]),
    )


def _avg_processing_hours(tasks: list[dict]) -> float:
    durations = [
        _hours_between(task.get("created_at") or "", task.get("updated_at") or "")
        for task in tasks
        if task.get("status") == "done"
    ]
    durations = [item for item in durations if item > 0]
    if not durations:
        return 0
    return round(sum(durations) / len(durations), 2)


def _sla_overdue_ranking(tasks: list[dict], generated_at: datetime, limit: int) -> list[dict]:
    items = []
    for task in tasks:
        if task.get("status") != "overdue":
            continue
        due_at = _parse_datetime(task.get("due_at") or "")
        overdue_hours = 0 if not due_at else round(max((generated_at - due_at).total_seconds() / 3600, 0), 2)
        items.append(
            {
                "task_id": task.get("id") or "",
                "report_id": task.get("report_id") or "",
                "title": task.get("title") or "",
                "task_type": task.get("task_type") or "",
                "customer_name": task.get("customer_name") or "",
                "assignee_role": task.get("assignee_role") or "",
                "due_at": task.get("due_at") or "",
                "overdue_hours": overdue_hours,
            }
        )
    return sorted(items, key=lambda item: (-item["overdue_hours"], item["due_at"]))[:limit]


def build_management_dashboard(
    report_dir: Optional[Path] = None,
    task_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
    review_file: Optional[Path] = None,
    now: Optional[str] = None,
    overdue_limit: int = 10,
) -> dict:
    generated_at = _generated_datetime(now)
    generated_at_text = (now or generated_at.replace(microsecond=0).isoformat())
    today = generated_at.date().isoformat()

    tasks = list_agent_tasks(task_file=task_file, audit_file=audit_file, now=generated_at_text)
    applications = sync_applications_from_reports(
        report_dir=report_dir,
        task_file=task_file,
        review_file=review_file,
        application_file=application_file,
    )
    loan_reports = _full_loan_reports(report_dir)
    low_confidence_items = _low_confidence_items(loan_reports, tasks)

    waiting_documents = [item for item in applications if item.get("current_status") == "waiting_documents"]
    manual_review_required = [item for item in applications if item.get("current_status") == "manual_review_required"]
    overdue_tasks = [task for task in tasks if task.get("status") == "overdue"]

    return {
        "generated_at": generated_at_text,
        "metrics": {
            "today_new_applications": len(
                [item for item in applications if _date_text(item.get("created_at") or "") == today]
            ),
            "waiting_documents": len(waiting_documents),
            "manual_review_required": len(manual_review_required),
            "overdue_tasks": len(overdue_tasks),
            "high_risk_applications": len([item for item in applications if _is_high_risk(item.get("current_risk_level") or "")]),
            "low_confidence_manual_reviews": len(low_confidence_items),
            "avg_processing_hours": _avg_processing_hours(tasks),
        },
        "role_backlog": _role_backlog(tasks),
        "risk_distribution": _risk_distribution(loan_reports),
        "application_trend_7d": _application_trend_7d(applications, generated_at),
        "sla_overdue_ranking": _sla_overdue_ranking(tasks, generated_at, overdue_limit),
        "low_confidence_items": low_confidence_items,
    }
