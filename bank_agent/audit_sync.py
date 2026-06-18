from __future__ import annotations

from pathlib import Path
from typing import Optional

from bank_agent.application_store import get_application_file, list_applications, sync_applications_from_reports
from bank_agent.audit_store import append_audit_event, get_audit_file, list_audit_events
from bank_agent.document_store import get_document_index_file, list_document_uploads
from bank_agent.report_store import get_report, get_report_dir
from bank_agent.review_store import get_review_file, list_manual_reviews
from bank_agent.task_store import get_task_file, list_agent_tasks


def _context(application: dict) -> dict:
    return {
        "application_id": application.get("application_id") or "",
        "root_report_id": application.get("root_report_id") or "",
    }


def _report_status(report: dict) -> str:
    status = (((report.get("result") or {}).get("agent_decision") or {}).get("application_status") or "")
    if status == "auto_pass":
        return "approved"
    return status or "submitted"


def sync_audit_events_from_sources(
    report_dir: Optional[Path] = None,
    task_file: Optional[Path] = None,
    review_file: Optional[Path] = None,
    document_index_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> list[dict]:
    report_dir = Path(report_dir) if report_dir else get_report_dir()
    task_file = Path(task_file) if task_file else get_task_file()
    review_file = Path(review_file) if review_file else get_review_file()
    document_index_file = Path(document_index_file) if document_index_file else get_document_index_file()
    application_file = Path(application_file) if application_file else get_application_file()
    audit_file = Path(audit_file) if audit_file else get_audit_file()

    sync_applications_from_reports(
        report_dir=report_dir,
        task_file=task_file,
        review_file=review_file,
        application_file=application_file,
    )
    applications = list_applications(application_file=application_file)
    tasks = list_agent_tasks(task_file=task_file)
    uploads = list_document_uploads(index_file=document_index_file)
    reviews = list_manual_reviews(review_file=review_file)

    for application in applications:
        context = _context(application)
        append_audit_event(
            event_type="application_created",
            title="创建申请单",
            detail="客户：%s" % (application.get("customer_name") or "-"),
            after_status=application.get("current_status") or "",
            created_at=application.get("created_at") or "",
            audit_file=audit_file,
            event_key="application_created:%s" % application.get("application_id"),
            **context,
        )

        report_ids = set(application.get("report_ids") or [])
        for report_id in report_ids:
            try:
                report = get_report(report_id, report_dir=report_dir)
            except (FileNotFoundError, ValueError):
                continue
            append_audit_event(
                event_type="report_created",
                title="生成贷款初审报告",
                detail="风险等级：%s；处理建议：%s" % (report.get("risk_level") or "-", report.get("recommendation") or "-"),
                report_id=report_id,
                after_status=_report_status(report),
                created_at=report.get("created_at") or "",
                audit_file=audit_file,
                event_key="report_created:%s" % report_id,
                **context,
            )

        for task in tasks:
            if task.get("report_id") not in report_ids:
                continue
            append_audit_event(
                event_type="task_created",
                title="生成待办",
                detail=task.get("title") or task.get("task_type") or "",
                report_id=task.get("report_id") or "",
                task_id=task.get("id") or "",
                after_status=task.get("application_status") or "",
                created_at=task.get("created_at") or "",
                audit_file=audit_file,
                event_key="task_created:%s" % (task.get("id") or ""),
                **context,
            )
            if task.get("status") == "done":
                append_audit_event(
                    event_type="task_completed",
                    title="完成待办",
                    detail=task.get("title") or task.get("task_type") or "",
                    report_id=task.get("report_id") or "",
                    task_id=task.get("id") or "",
                    created_at=task.get("updated_at") or task.get("created_at") or "",
                    audit_file=audit_file,
                    event_key="task_completed:%s" % (task.get("id") or ""),
                    **context,
                )

        for upload in uploads:
            if upload.get("report_id") not in report_ids:
                continue
            append_audit_event(
                event_type="document_uploaded",
                title="上传补充材料",
                detail="%s：%s" % (upload.get("document_code") or "-", upload.get("file_name") or "-"),
                report_id=upload.get("report_id") or "",
                task_id=upload.get("task_id") or "",
                metadata={
                    "document_code": upload.get("document_code"),
                    "file_name": upload.get("file_name"),
                    "size_bytes": upload.get("size_bytes"),
                },
                created_at=upload.get("created_at") or "",
                audit_file=audit_file,
                event_key="document_uploaded:%s" % (upload.get("id") or ""),
                **context,
            )

        for review in reviews:
            if review.get("report_id") not in report_ids:
                continue
            append_audit_event(
                event_type="manual_review_completed",
                title="完成人工复核",
                detail="%s：%s" % (review.get("decision_label") or review.get("decision") or "-", review.get("comment") or "-"),
                report_id=review.get("report_id") or "",
                task_id=review.get("task_id") or "",
                actor=review.get("reviewer") or "system",
                metadata={
                    "review_id": review.get("id"),
                    "requested_documents": review.get("requested_documents") or [],
                    "structured_opinion": review.get("structured_opinion") or {},
                    "structured_summary": review.get("structured_summary") or [],
                },
                created_at=review.get("created_at") or "",
                audit_file=audit_file,
                event_key="manual_review_completed:%s" % (review.get("id") or ""),
                **context,
            )

    return list_audit_events(audit_file=audit_file)
