from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from bank_agent.db import get_database_file, is_database_file, migrate_json_directory_records_once, read_json_records
from bank_agent.document_store import get_document_index_file, list_document_uploads
from bank_agent.report_store import DEFAULT_REPORT_DIR, get_report, get_report_dir
from bank_agent.review_store import get_review_file, list_manual_reviews
from bank_agent.task_store import get_task_file, list_agent_tasks


TASK_TYPE_LABELS = {
    "document_request": "补充申请材料",
    "manual_review": "人工复核",
}

TASK_STATUS_LABELS = {
    "open": "待处理",
    "overdue": "已超时",
    "done": "已处理",
}


def _read_reports(report_dir: Path) -> list[dict]:
    if is_database_file(report_dir):
        if Path(report_dir).resolve() == get_database_file().resolve():
            migrate_json_directory_records_once("reports", DEFAULT_REPORT_DIR, report_dir, "id")
        return read_json_records("reports", report_dir)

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
    return reports


def _source_report_id(report: dict) -> str:
    return ((report.get("input") or {}).get("source_report_id") or "").strip()


def _root_report_id(report_id: str, report_dir: Path) -> str:
    seen = set()
    current_id = report_id
    while current_id and current_id not in seen:
        seen.add(current_id)
        current = get_report(current_id, report_dir=report_dir)
        source_id = _source_report_id(current)
        if not source_id:
            return current_id
        current_id = source_id
    return report_id


def _collect_report_chain(root_report_id: str, reports: list[dict]) -> list[dict]:
    by_source = {}
    by_id = {}
    for report in reports:
        report_id = report.get("id")
        if not report_id:
            continue
        by_id[report_id] = report
        source_id = _source_report_id(report)
        if source_id:
            by_source.setdefault(source_id, []).append(report)

    chain = []
    queue = [root_report_id]
    seen = set()
    while queue:
        report_id = queue.pop(0)
        if report_id in seen:
            continue
        seen.add(report_id)
        report = by_id.get(report_id)
        if report:
            chain.append(report)
        for child in by_source.get(report_id, []):
            child_id = child.get("id")
            if child_id and child_id not in seen:
                queue.append(child_id)

    return sorted(chain, key=lambda item: (item.get("created_at") or "", item.get("id") or ""))


def _report_depths(root_report_id: str, reports: list[dict]) -> dict[str, int]:
    by_source = {}
    for report in reports:
        source_id = _source_report_id(report)
        if source_id:
            by_source.setdefault(source_id, []).append(report.get("id"))

    depths = {root_report_id: 0}
    queue = [root_report_id]
    while queue:
        report_id = queue.pop(0)
        depth = depths[report_id]
        for child_id in by_source.get(report_id, []):
            if child_id and child_id not in depths:
                depths[child_id] = depth + 1
                queue.append(child_id)
    return depths


def _task_label(task: dict) -> str:
    return task.get("title") or TASK_TYPE_LABELS.get(task.get("task_type"), task.get("task_type") or "Agent 待办")


def _status_label(status: str) -> str:
    return TASK_STATUS_LABELS.get(status, status or "")


def _report_summary(report: dict) -> dict:
    result = report.get("result") or {}
    decision = result.get("agent_decision") or {}
    return {
        "id": report.get("id"),
        "type": report.get("type"),
        "created_at": report.get("created_at"),
        "customer_name": report.get("customer_name") or (result.get("customer") or {}).get("name") or "",
        "risk_level": report.get("risk_level") or (result.get("risk_result") or {}).get("risk_level") or "",
        "recommendation": report.get("recommendation") or (result.get("risk_result") or {}).get("recommendation") or "",
        "application_status": decision.get("application_status") or "",
        "status_label": decision.get("status_label") or decision.get("application_status") or "",
        "source_report_id": _source_report_id(report),
    }


def _make_event(
    time: str,
    event_type: str,
    title: str,
    detail: str,
    priority: int,
    report_id: str = "",
    task_id: str = "",
    status: str = "",
    reference_id: str = "",
) -> dict:
    sort_key = [time or "", priority, event_type, reference_id or report_id or task_id or ""]
    return {
        "time": time or "",
        "event_type": event_type,
        "title": title,
        "detail": detail,
        "report_id": report_id,
        "task_id": task_id,
        "status": status,
        "reference_id": reference_id,
        "sort_key": sort_key,
    }


def _build_events(
    reports: list[dict],
    tasks: list[dict],
    uploads: list[dict],
    reviews: list[dict],
) -> list[dict]:
    events = []
    for report in reports:
        summary = _report_summary(report)
        detail = "风险等级：%s；处理建议：%s" % (summary["risk_level"] or "-", summary["recommendation"] or "-")
        events.append(
            _make_event(
                summary["created_at"],
                "report_created",
                "生成贷款初审报告" if report.get("type") == "loan_review" else "生成业务报告",
                detail,
                10,
                report_id=summary["id"],
                status=summary["application_status"],
                reference_id=summary["id"],
            )
        )

    for task in tasks:
        title = _task_label(task)
        events.append(
            _make_event(
                task.get("created_at") or "",
                "task_created",
                "生成待办：%s" % title,
                "状态：%s；处理角色：%s" % (_status_label(task.get("status")), task.get("assignee_role") or "-"),
                20,
                report_id=task.get("report_id") or "",
                task_id=task.get("id") or "",
                status=task.get("status") or "",
                reference_id=task.get("id") or "",
            )
        )
        if task.get("status") == "done":
            events.append(
                _make_event(
                    task.get("updated_at") or task.get("created_at") or "",
                    "task_done",
                    "完成待办：%s" % title,
                    "待办已处理",
                    60,
                    report_id=task.get("report_id") or "",
                    task_id=task.get("id") or "",
                    status=task.get("status") or "",
                    reference_id=task.get("id") or "",
                )
            )

    for upload in uploads:
        events.append(
            _make_event(
                upload.get("created_at") or "",
                "document_uploaded",
                "上传材料：%s" % (upload.get("document_code") or "-"),
                "%s；%s bytes" % (upload.get("file_name") or "-", upload.get("size_bytes") or 0),
                30,
                report_id=upload.get("report_id") or "",
                task_id=upload.get("task_id") or "",
                status="uploaded",
                reference_id=upload.get("id") or "",
            )
        )

    for review in reviews:
        events.append(
            _make_event(
                review.get("created_at") or "",
                "manual_review",
                "人工复核：%s" % (review.get("decision_label") or review.get("decision") or "-"),
                "%s：%s" % (review.get("reviewer") or "-", review.get("comment") or "-"),
                50,
                report_id=review.get("report_id") or "",
                task_id=review.get("task_id") or "",
                status=review.get("decision") or "",
                reference_id=review.get("id") or "",
            )
        )

    return sorted(events, key=lambda item: item["sort_key"])


def build_application_timeline(
    report_id: str,
    report_dir: Optional[Path] = None,
    task_file: Optional[Path] = None,
    document_index_file: Optional[Path] = None,
    review_file: Optional[Path] = None,
) -> dict:
    report_dir = Path(report_dir) if report_dir else get_report_dir()
    task_file = Path(task_file) if task_file else get_task_file()
    document_index_file = Path(document_index_file) if document_index_file else get_document_index_file()
    review_file = Path(review_file) if review_file else get_review_file()

    root_report_id = _root_report_id(report_id, report_dir)
    reports = _collect_report_chain(root_report_id, _read_reports(report_dir))
    report_ids = {report.get("id") for report in reports if report.get("id")}
    depths = _report_depths(root_report_id, reports)
    current_report = max(
        reports,
        key=lambda item: (item.get("created_at") or "", depths.get(item.get("id"), 0), item.get("id") or ""),
    )
    current_summary = _report_summary(current_report)

    tasks = [
        task for task in list_agent_tasks(task_file=task_file)
        if task.get("report_id") in report_ids
    ]
    task_ids = {task.get("id") for task in tasks if task.get("id")}

    uploads = [
        upload for upload in list_document_uploads(index_file=document_index_file)
        if upload.get("report_id") in report_ids or upload.get("task_id") in task_ids
    ]
    reviews = [
        review for review in list_manual_reviews(review_file=review_file)
        if review.get("report_id") in report_ids or review.get("task_id") in task_ids
    ]

    timeline = _build_events(reports, tasks, uploads, reviews)
    return {
        "application": {
            "root_report_id": root_report_id,
            "view_report_id": report_id,
            "current_report_id": current_summary["id"],
            "customer_name": current_summary["customer_name"],
            "current_status": current_summary["application_status"],
            "current_status_label": current_summary["status_label"],
            "current_risk_level": current_summary["risk_level"],
            "current_recommendation": current_summary["recommendation"],
        },
        "reports": [_report_summary(report) for report in reports],
        "tasks": sorted(tasks, key=lambda item: (item.get("created_at") or "", item.get("id") or "")),
        "uploads": sorted(uploads, key=lambda item: (item.get("created_at") or "", item.get("id") or "")),
        "manual_reviews": sorted(reviews, key=lambda item: (item.get("created_at") or "", item.get("id") or "")),
        "timeline": timeline,
    }
