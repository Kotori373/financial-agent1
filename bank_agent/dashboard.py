from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.audit_store import list_audit_events
from bank_agent.report_store import list_reports
from bank_agent.review_store import list_manual_reviews
from bank_agent.task_store import list_agent_tasks


RISK_LEVELS = ["低风险", "中风险", "高风险"]
RECENT_AUDIT_EVENT_TYPES = {"approval_role_mismatch", "task_overdue", "task_reminded"}


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _date_text(value: str) -> str:
    return str(value or "")[:10]


def _event_time(task: dict) -> str:
    return task.get("updated_at") or task.get("created_at") or ""


def _is_today(value: str, today: str) -> bool:
    return _date_text(value) == today


def _task_detail(task: dict) -> str:
    task_type = task.get("task_type")
    status = task.get("status")
    if status == "overdue":
        return "已超过截止时间 %s" % (task.get("due_at") or "-")
    if task_type == "document_request" and status == "open":
        return "等待客户补充材料"
    if task_type == "manual_review" and status == "open":
        return "等待客户经理人工复核"
    if task_type == "document_request":
        return "补材料待办已处理"
    if task_type == "manual_review":
        return "人工复核待办已处理"
    return task.get("next_action") or "-"


def _recent_actions(tasks: list[dict], limit: int) -> list[dict]:
    return [
        {
            "task_id": task.get("id"),
            "time": _event_time(task),
            "title": task.get("title"),
            "task_type": task.get("task_type"),
            "status": task.get("status"),
            "customer_name": task.get("customer_name"),
            "risk_level": task.get("risk_level"),
            "report_id": task.get("report_id"),
            "detail": _task_detail(task),
        }
        for task in tasks
    ]


def _recent_audit_actions(events: list[dict]) -> list[dict]:
    return [
        {
            "task_id": event.get("task_id"),
            "time": event.get("created_at"),
            "title": event.get("title"),
            "task_type": "audit_event",
            "event_type": event.get("event_type"),
            "status": event.get("after_status") or "",
            "customer_name": "",
            "risk_level": "",
            "report_id": event.get("report_id"),
            "detail": event.get("detail"),
            "actor": event.get("actor"),
        }
        for event in events
        if event.get("event_type") in RECENT_AUDIT_EVENT_TYPES
    ]


def _recent_combined_actions(tasks: list[dict], audit_events: list[dict], limit: int) -> list[dict]:
    actions = _recent_actions(tasks, limit) + _recent_audit_actions(audit_events)
    return sorted(actions, key=lambda item: item.get("time") or "", reverse=True)[:limit]


def _risk_distribution(reports: list[dict]) -> dict:
    distribution = {level: 0 for level in RISK_LEVELS}
    for report in reports:
        level = report.get("risk_level") or "未评定"
        if level not in distribution:
            distribution[level] = 0
        distribution[level] += 1
    return distribution


def _task_counts(tasks: list[dict], today: str) -> dict:
    open_tasks = [task for task in tasks if task.get("status") == "open"]
    overdue_tasks = [task for task in tasks if task.get("status") == "overdue"]
    pending_tasks = open_tasks + overdue_tasks
    done_tasks = [task for task in tasks if task.get("status") == "done"]
    return {
        "total": len(tasks),
        "open": len(open_tasks),
        "overdue": len(overdue_tasks),
        "pending": len(pending_tasks),
        "done": len(done_tasks),
        "done_today": len([task for task in done_tasks if _is_today(_event_time(task), today)]),
        "document_request_open": len([task for task in open_tasks if task.get("task_type") == "document_request"]),
        "manual_review_open": len([task for task in open_tasks if task.get("task_type") == "manual_review"]),
        "document_request_pending": len([task for task in pending_tasks if task.get("task_type") == "document_request"]),
        "manual_review_pending": len([task for task in pending_tasks if task.get("task_type") == "manual_review"]),
    }


def build_agent_dashboard(
    task_file: Optional[Path] = None,
    report_dir: Optional[Path] = None,
    review_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
    reviewer_role: Optional[str] = None,
    recent_limit: int = 5,
    now: Optional[str] = None,
) -> dict:
    generated_at = now or _now_text()
    today = _date_text(generated_at)
    tasks = list_agent_tasks(task_file=task_file, reviewer_role=reviewer_role, audit_file=audit_file, now=now)
    loan_reports = list_reports(report_type="loan_review", report_dir=report_dir)
    reviews = list_manual_reviews(review_file=review_file)
    audit_events = list_audit_events(audit_file=audit_file)

    return {
        "generated_at": generated_at,
        "reviewer_role": reviewer_role or "",
        "task_counts": _task_counts(tasks, today),
        "risk_distribution": _risk_distribution(loan_reports),
        "recent_actions": _recent_combined_actions(tasks, audit_events, recent_limit),
        "recent_reviews": reviews[:recent_limit],
        "report_counts": {
            "loan_review": len(loan_reports),
        },
    }
