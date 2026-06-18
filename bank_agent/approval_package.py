from __future__ import annotations

import html
import json
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.application_store import get_application, sync_applications_from_reports
from bank_agent.application_timeline import build_application_timeline
from bank_agent.audit_store import get_audit_file, list_audit_events
from bank_agent.document_store import get_document_index_file
from bank_agent.report_store import get_report, get_report_dir
from bank_agent.review_store import get_review_file
from bank_agent.sensitive_data import sanitize_sensitive_data
from bank_agent.task_store import get_task_file


SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _safe_id(value: str, field: str) -> str:
    if not SAFE_ID_RE.match(value or ""):
        raise ValueError("%s is invalid" % field)
    return value


def _source_report_id(report: dict) -> str:
    return ((report.get("input") or {}).get("source_report_id") or "").strip()


def _report_item(report: dict) -> dict:
    result = report.get("result") or {}
    risk = result.get("risk_result") or {}
    decision = result.get("agent_decision") or {}
    confidence = result.get("agent_confidence") or {}
    return {
        "id": report.get("id") or "",
        "type": report.get("type") or "",
        "created_at": report.get("created_at") or "",
        "customer_name": report.get("customer_name") or "",
        "risk_level": report.get("risk_level") or risk.get("risk_level") or "",
        "recommendation": report.get("recommendation") or risk.get("recommendation") or "",
        "source_report_id": _source_report_id(report),
        "application_status": decision.get("application_status") or "",
        "status_label": decision.get("status_label") or decision.get("application_status") or "",
        "rule_version": result.get("rule_version") or report.get("rule_version") or {},
        "approval_policy_version": result.get("approval_policy_version") or report.get("approval_policy_version") or {},
        "agent_confidence": confidence,
        "triggered_rules": risk.get("triggered_rules") or [],
        "score_details": risk.get("score_details") or [],
        "risk_traceability": risk.get("risk_traceability") or [],
        "audit_trail": result.get("audit_trail") or [],
        "input": report.get("input") or {},
        "result": result,
    }


def _collect_audit_events(application: dict, timeline: dict, audit_file: Path) -> list[dict]:
    events = []
    seen = set()

    def add_many(items: list[dict]) -> None:
        for item in items:
            event_id = item.get("id") or item.get("event_key") or json.dumps(item, ensure_ascii=False, sort_keys=True)
            if event_id in seen:
                continue
            seen.add(event_id)
            events.append(item)

    application_id = application.get("application_id") or ""
    if application_id:
        add_many(list_audit_events(application_id=application_id, audit_file=audit_file))

    for report in timeline.get("reports") or []:
        report_id = report.get("id") or ""
        if report_id:
            add_many(list_audit_events(report_id=report_id, audit_file=audit_file))

    for task in timeline.get("tasks") or []:
        task_id = task.get("id") or ""
        if task_id:
            add_many(list_audit_events(task_id=task_id, audit_file=audit_file))

    return sorted(events, key=lambda item: (item.get("created_at") or "", item.get("id") or ""))


def _empty_timeline(application: dict) -> dict:
    return {
        "application": {
            "root_report_id": application.get("root_report_id") or "",
            "view_report_id": application.get("application_id") or "",
            "current_report_id": application.get("current_report_id") or "",
            "customer_name": application.get("customer_name") or "",
            "current_status": application.get("current_status") or "",
            "current_status_label": application.get("current_status_label") or application.get("current_status") or "",
            "current_risk_level": application.get("current_risk_level") or "",
            "current_recommendation": application.get("current_recommendation") or "",
        },
        "reports": [],
        "tasks": [],
        "uploads": [],
        "manual_reviews": [],
        "timeline": [],
    }


def _build_timeline(application: dict, report_dir: Path, task_file: Path, document_index_file: Path, review_file: Path) -> dict:
    for report_id in [
        application.get("current_report_id") or "",
        application.get("root_report_id") or "",
        *reversed(application.get("report_ids") or []),
    ]:
        if not report_id:
            continue
        try:
            return build_application_timeline(
                report_id,
                report_dir=report_dir,
                task_file=task_file,
                document_index_file=document_index_file,
                review_file=review_file,
            )
        except FileNotFoundError:
            continue
    return _empty_timeline(application)


def _full_reports(timeline: dict, report_dir: Path) -> list[dict]:
    reports = []
    for summary in timeline.get("reports") or []:
        report_id = summary.get("id") or ""
        if not report_id:
            continue
        try:
            reports.append(_report_item(get_report(report_id, report_dir=report_dir)))
        except (FileNotFoundError, ValueError):
            continue
    return reports


def _manifest(package: dict) -> dict:
    return {
        "report_count": len(package.get("reports") or []),
        "task_count": len(package.get("tasks") or []),
        "document_upload_count": len(package.get("document_uploads") or []),
        "manual_review_count": len(package.get("manual_reviews") or []),
        "audit_event_count": len(package.get("audit_events") or []),
        "timeline_event_count": len(package.get("timeline") or []),
    }


def build_approval_package(
    application_id: str,
    report_dir: Optional[Path] = None,
    task_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
    document_index_file: Optional[Path] = None,
    review_file: Optional[Path] = None,
    now: Optional[str] = None,
) -> dict:
    _safe_id(application_id, "application_id")
    report_dir = Path(report_dir) if report_dir else get_report_dir()
    task_file = Path(task_file) if task_file else get_task_file()
    audit_file = Path(audit_file) if audit_file else get_audit_file()
    document_index_file = Path(document_index_file) if document_index_file else get_document_index_file()
    review_file = Path(review_file) if review_file else get_review_file()

    sync_applications_from_reports(
        report_dir=report_dir,
        task_file=task_file,
        review_file=review_file,
        application_file=application_file,
    )
    application = get_application(application_id, application_file=application_file, task_file=task_file)
    timeline = _build_timeline(application, report_dir, task_file, document_index_file, review_file)
    reports = _full_reports(timeline, report_dir)
    audit_events = _collect_audit_events(application, timeline, audit_file)
    generated_at = now or _now_text()

    package = {
        "id": "approval-package-%s" % application_id,
        "package_type": "loan_approval_package",
        "generated_at": generated_at,
        "application": application,
        "final_summary": {
            "current_report_id": application.get("current_report_id") or timeline.get("application", {}).get("current_report_id") or "",
            "current_status": application.get("current_status") or "",
            "current_status_label": application.get("current_status_label") or "",
            "current_risk_level": application.get("current_risk_level") or "",
            "current_recommendation": application.get("current_recommendation") or "",
            "last_review_id": application.get("last_review_id") or "",
        },
        "reports": reports,
        "tasks": timeline.get("tasks") or [],
        "document_uploads": timeline.get("uploads") or [],
        "manual_reviews": timeline.get("manual_reviews") or [],
        "audit_events": audit_events,
        "timeline": timeline.get("timeline") or [],
    }
    package["manifest"] = _manifest(package)
    return package


def _escaped(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _table(title: str, headers: list[str], rows: list[dict], keys: list[str]) -> str:
    head = "".join("<th>%s</th>" % _escaped(header) for header in headers)
    if rows:
        body_rows = []
        for row in rows:
            body_rows.append("<tr>%s</tr>" % "".join("<td>%s</td>" % _escaped(row.get(key) or "-") for key in keys))
        body = "".join(body_rows)
    else:
        body = '<tr><td colspan="%s">暂无记录</td></tr>' % len(headers)
    return """
    <section>
      <h2>%s</h2>
      <table>
        <thead><tr>%s</tr></thead>
        <tbody>%s</tbody>
      </table>
    </section>
    """ % (_escaped(title), head, body)


def _key_values(title: str, values: list[tuple[str, object]]) -> str:
    rows = "".join(
        "<tr><th>%s</th><td>%s</td></tr>" % (_escaped(label), _escaped(value or "-"))
        for label, value in values
    )
    return """
    <section>
      <h2>%s</h2>
      <table><tbody>%s</tbody></table>
    </section>
    """ % (_escaped(title), rows)


def _version_label(version: dict) -> str:
    if not isinstance(version, dict) or not version:
        return ""
    version_number = version.get("version_number")
    version_id = version.get("id") or ""
    if version_number:
        return "V%s %s" % (version_number, version_id)
    return version_id


def _report_rows_for_archive(reports: list[dict]) -> list[dict]:
    rows = []
    for report in reports:
        item = dict(report)
        item["rule_version_label"] = _version_label(report.get("rule_version") or {})
        item["approval_policy_version_label"] = _version_label(report.get("approval_policy_version") or {})
        rows.append(item)
    return rows


def render_approval_package_html(package: dict) -> str:
    package = sanitize_sensitive_data(deepcopy(package or {}))
    application = package.get("application") or {}
    final_summary = package.get("final_summary") or {}
    manifest = package.get("manifest") or {}
    report_rows = _report_rows_for_archive(package.get("reports") or [])

    sections = [
        _key_values(
            "基本信息",
            [
                ("审批包编号", package.get("id") or ""),
                ("生成时间", package.get("generated_at") or ""),
                ("申请编号", application.get("application_id") or ""),
                ("客户", application.get("customer_name") or ""),
                ("贷款金额", application.get("loan_amount") or 0),
                ("当前状态", final_summary.get("current_status_label") or final_summary.get("current_status") or ""),
                ("当前风险", final_summary.get("current_risk_level") or ""),
                ("处理建议", final_summary.get("current_recommendation") or ""),
                ("当前报告", final_summary.get("current_report_id") or ""),
            ],
        ),
        _key_values(
            "归档清单",
            [
                ("报告数量", manifest.get("report_count") or 0),
                ("待办数量", manifest.get("task_count") or 0),
                ("材料上传数量", manifest.get("document_upload_count") or 0),
                ("人工复核数量", manifest.get("manual_review_count") or 0),
                ("审计事件数量", manifest.get("audit_event_count") or 0),
                ("时间线事件数量", manifest.get("timeline_event_count") or 0),
            ],
        ),
        _table(
            "报告链",
            ["报告编号", "生成时间", "风险等级", "处理建议", "申请状态", "规则版本", "审批策略版本"],
            report_rows,
            ["id", "created_at", "risk_level", "recommendation", "status_label", "rule_version_label", "approval_policy_version_label"],
        ),
        _table("待办记录", ["待办编号", "标题", "状态", "处理岗位", "截止时间"], package.get("tasks") or [], ["id", "title", "status", "assignee_role", "due_at"]),
        _table("材料上传记录", ["材料编号", "材料类型", "文件名", "大小", "上传时间"], package.get("document_uploads") or [], ["id", "document_code", "file_name", "size_bytes", "created_at"]),
        _table("人工复核记录", ["复核编号", "结论", "复核人", "复核岗位", "复核时间"], package.get("manual_reviews") or [], ["id", "decision_label", "reviewer", "reviewer_role", "created_at"]),
        _table("审计日志", ["事件编号", "事件", "操作人", "时间", "详情"], package.get("audit_events") or [], ["id", "title", "actor", "created_at", "detail"]),
    ]

    return """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>银行信贷审批包 - %s</title>
  <style>
    body { font-family: Arial, "Microsoft YaHei", sans-serif; color: #102a43; margin: 32px; line-height: 1.5; }
    h1 { margin: 0 0 18px; font-size: 24px; }
    h2 { margin: 22px 0 10px; font-size: 16px; }
    table { width: 100%%; border-collapse: collapse; margin-bottom: 12px; font-size: 13px; }
    th, td { border: 1px solid #d8e0e8; padding: 8px 10px; text-align: left; vertical-align: top; }
    th { background: #f5f8fb; font-weight: 700; }
    .note { color: #52616f; font-size: 12px; margin-bottom: 18px; }
    @media print { body { margin: 18mm; } }
  </style>
</head>
<body>
  <h1>银行信贷审批包</h1>
  <div class="note">本文件用于内部审批归档和复核留痕，页面展示已对敏感字段做脱敏处理。</div>
  %s
</body>
</html>
""" % (_escaped(application.get("application_id") or ""), "\n".join(sections))


def _line_text(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).strip()


def _append_pdf_kv(lines: list[str], label: str, value) -> None:
    lines.append("%s：%s" % (label, _line_text(value) or "-"))


def _append_pdf_section(lines: list[str], title: str) -> None:
    if lines:
        lines.append("")
    lines.append("【%s】" % title)


def _wrap_pdf_line(line: str, width: int = 46) -> list[str]:
    line = _line_text(line)
    if not line:
        return [""]
    chunks = []
    while line:
        chunks.append(line[:width])
        line = line[width:]
    return chunks


def _pdf_text_hex(text: str) -> str:
    return _line_text(text).encode("utf-16-be").hex().upper()


def _pdf_stream_for_lines(lines: list[str]) -> bytes:
    parts = [b"BT", b"/F1 11 Tf", b"50 800 Td"]
    for line in lines:
        if line:
            parts.append(("<%s> Tj" % _pdf_text_hex(line)).encode("ascii"))
        parts.append(b"0 -16 Td")
    parts.append(b"ET")
    return b"\n".join(parts)


def _pdf_object(body: bytes) -> bytes:
    return body if isinstance(body, bytes) else str(body).encode("ascii")


def _build_pdf(lines: list[str]) -> bytes:
    page_lines = []
    current = []
    for line in lines:
        for wrapped in _wrap_pdf_line(line):
            current.append(wrapped)
            if len(current) >= 46:
                page_lines.append(current)
                current = []
    if current:
        page_lines.append(current)
    if not page_lines:
        page_lines = [["银行信贷审批包"]]

    objects: list[bytes | None] = [
        None,
        None,
        b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [4 0 R] >>",
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> /FontDescriptor 5 0 R >>",
        b"<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 /FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 700 /StemV 80 >>",
    ]
    page_ids = []
    for lines_for_page in page_lines:
        content = _pdf_stream_for_lines(lines_for_page)
        page_id = len(objects) + 1
        content_id = page_id + 1
        page_ids.append(page_id)
        objects.append(
            _pdf_object(
                "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                "/Resources << /Font << /F1 3 0 R >> >> /Contents %s 0 R >>" % content_id
            )
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")

    kids = " ".join("%s 0 R" % page_id for page_id in page_ids)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = _pdf_object("<< /Type /Pages /Kids [%s] /Count %s >>" % (kids, len(page_ids)))

    pdf = bytearray(b"%PDF-1.4\n%\xE2\xE3\xCF\xD3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(("%d 0 obj\n" % index).encode("ascii"))
        pdf.extend(obj or b"")
        pdf.extend(b"\nendobj\n")

    xref_at = len(pdf)
    pdf.extend(("xref\n0 %d\n" % (len(objects) + 1)).encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(("%010d 00000 n \n" % offset).encode("ascii"))
    pdf.extend(
        (
            "trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF"
            % (len(objects) + 1, xref_at)
        ).encode("ascii")
    )
    return bytes(pdf)


def render_approval_package_pdf(package: dict) -> bytes:
    package = sanitize_sensitive_data(deepcopy(package or {}))
    application = package.get("application") or {}
    final_summary = package.get("final_summary") or {}
    manifest = package.get("manifest") or {}
    reports = _report_rows_for_archive(package.get("reports") or [])

    lines = ["银行信贷审批包", "本文件用于内部审批归档和复核留痕，展示内容已做敏感字段脱敏。"]
    _append_pdf_section(lines, "基本信息")
    for label, value in [
        ("审批包编号", package.get("id") or ""),
        ("生成时间", package.get("generated_at") or ""),
        ("申请编号", application.get("application_id") or ""),
        ("客户", application.get("customer_name") or ""),
        ("贷款金额", application.get("loan_amount") or 0),
        ("当前状态", final_summary.get("current_status_label") or final_summary.get("current_status") or ""),
        ("当前风险", final_summary.get("current_risk_level") or ""),
        ("处理建议", final_summary.get("current_recommendation") or ""),
        ("当前报告", final_summary.get("current_report_id") or ""),
    ]:
        _append_pdf_kv(lines, label, value)

    _append_pdf_section(lines, "归档清单")
    for label, value in [
        ("报告数量", manifest.get("report_count") or 0),
        ("待办数量", manifest.get("task_count") or 0),
        ("材料上传数量", manifest.get("document_upload_count") or 0),
        ("人工复核数量", manifest.get("manual_review_count") or 0),
        ("审计事件数量", manifest.get("audit_event_count") or 0),
        ("时间线事件数量", manifest.get("timeline_event_count") or 0),
    ]:
        _append_pdf_kv(lines, label, value)

    _append_pdf_section(lines, "报告链与规则版本")
    if reports:
        for report in reports:
            lines.append(
                "%s｜%s｜%s｜规则：%s｜审批策略：%s"
                % (
                    report.get("id") or "-",
                    report.get("risk_level") or "-",
                    report.get("recommendation") or "-",
                    report.get("rule_version_label") or "-",
                    report.get("approval_policy_version_label") or "-",
                )
            )
    else:
        lines.append("暂无报告记录")

    _append_pdf_section(lines, "材料核验")
    uploads = package.get("document_uploads") or []
    if uploads:
        for upload in uploads:
            lines.append(
                "%s｜%s｜%s｜%s"
                % (
                    upload.get("id") or "-",
                    upload.get("document_code") or "-",
                    upload.get("file_name") or "-",
                    upload.get("verification_status") or upload.get("status") or "已归档",
                )
            )
    else:
        lines.append("暂无材料上传记录")

    _append_pdf_section(lines, "人工复核")
    reviews = package.get("manual_reviews") or []
    if reviews:
        for review in reviews:
            lines.append(
                "%s｜%s｜%s｜%s｜%s"
                % (
                    review.get("id") or "-",
                    review.get("decision_label") or review.get("decision") or "-",
                    review.get("reviewer") or "-",
                    review.get("reviewer_role") or "-",
                    review.get("created_at") or "-",
                )
            )
    else:
        lines.append("暂无人工复核记录")

    _append_pdf_section(lines, "审计日志")
    events = package.get("audit_events") or []
    if events:
        for event in events:
            lines.append(
                "%s｜%s｜%s｜%s"
                % (
                    event.get("id") or "-",
                    event.get("title") or event.get("event_type") or "-",
                    event.get("actor") or "-",
                    event.get("created_at") or "-",
                )
            )
            if event.get("detail"):
                lines.append("详情：%s" % event.get("detail"))
    else:
        lines.append("暂无审计日志")

    return _build_pdf(lines)
