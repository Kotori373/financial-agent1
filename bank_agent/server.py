from __future__ import annotations

import argparse
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from bank_agent.agent import parse_statement_preview, run_loan_review, run_post_loan_monitor, run_rules_sandbox
from bank_agent.application_timeline import build_application_timeline
from bank_agent.application_store import (
    get_application,
    list_applications,
    sync_applications_from_reports,
    upsert_application_from_report,
)
from bank_agent.approval_package import build_approval_package, render_approval_package_html, render_approval_package_pdf
from bank_agent.audit_store import append_audit_event, get_audit_file, list_audit_events
from bank_agent.audit_sync import sync_audit_events_from_sources
from bank_agent.dashboard import build_agent_dashboard
from bank_agent.decision_replay import batch_replay_loan_reports, replay_loan_report
from bank_agent.document_store import list_document_uploads
from bank_agent.exception_store import (
    create_exception_task,
    escalate_exception_task,
    ignore_exception_task,
    list_exception_tasks,
    retry_exception_task,
)
from bank_agent.permission_matrix import load_permission_matrix, save_permission_matrix, view_permission_matrix
from bank_agent.permission_matrix_version_store import (
    create_permission_matrix_version,
    get_permission_matrix_version,
    list_permission_matrix_versions,
    summarize_permission_matrix_version,
)
from bank_agent.management_dashboard import build_management_dashboard
from bank_agent.notification_store import close_notification, list_notifications, mark_notification_read
from bank_agent.report_store import get_report, list_reports, save_report
from bank_agent.review_store import list_manual_reviews
from bank_agent.role_responsibilities import build_role_responsibilities
from bank_agent.approval_policy import load_approval_policy, save_approval_policy
from bank_agent.approval_policy_version_store import (
    create_approval_policy_version,
    ensure_approval_policy_version_for_config,
    get_approval_policy_version,
    list_approval_policy_versions,
    summarize_approval_policy_version,
)
from bank_agent.rule_config import load_rule_config
from bank_agent.rule_change_request_store import (
    approve_rule_change_request,
    create_rule_change_request,
    list_rule_change_requests,
    reject_rule_change_request,
)
from bank_agent.rule_version_store import (
    ensure_rule_version_for_config,
    get_rule_version,
    list_rule_versions,
    summarize_rule_version,
)
from bank_agent.session_store import create_session, get_session_user
from bank_agent.storage_status import build_storage_status
from bank_agent.task_actions import complete_agent_task, process_manual_review_task, remind_agent_task, resubmit_document_task
from bank_agent.task_store import create_agent_task_from_report, list_agent_tasks
from bank_agent.user_directory import filter_applications_for_user, list_branches, list_departments, list_roles, list_users


ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"


def _bind_rule_version(result: dict, rule_version: dict) -> dict:
    summary = summarize_rule_version(rule_version)
    result["rule_version"] = summary
    result["rule_version_id"] = summary.get("id") or ""
    return result


def _bind_approval_policy_version(result: dict, approval_policy_version: dict) -> dict:
    summary = summarize_approval_policy_version(approval_policy_version)
    result["approval_policy_version"] = summary
    result["approval_policy_version_id"] = summary.get("id") or ""
    return result


def _empty_application_timeline(application: dict, view_id: str) -> dict:
    return {
        "application": {
            "root_report_id": application.get("root_report_id") or "",
            "view_report_id": view_id,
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


def _timeline_for_application_or_report(lookup_id: str) -> dict:
    try:
        application = get_application(lookup_id)
    except FileNotFoundError:
        return build_application_timeline(lookup_id)

    candidate_ids = []
    for report_id in [
        application.get("current_report_id") or "",
        application.get("root_report_id") or "",
        *reversed(application.get("report_ids") or []),
    ]:
        if report_id and report_id not in candidate_ids:
            candidate_ids.append(report_id)

    for report_id in candidate_ids:
        try:
            return build_application_timeline(report_id)
        except FileNotFoundError:
            continue

    return _empty_application_timeline(application, lookup_id)


class BankAgentHandler(BaseHTTPRequestHandler):
    server_version = "BankAgentMVP/0.1"

    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Session-Token")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, body: bytes, content_type: str, file_name: str = "") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if file_name:
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % file_name)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Session-Token")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PUT,OPTIONS")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8")
        if not raw:
            return {}
        return json.loads(raw)

    def _session_user(self) -> dict:
        return get_session_user(self.headers.get("X-Session-Token"))

    def _optional_session_user(self, strict: bool = False) -> dict:
        token = self.headers.get("X-Session-Token")
        if not token:
            return {}
        try:
            return get_session_user(token)
        except PermissionError:
            if strict:
                raise
            return {}

    def _exception_for_error(self, path: str, payload, error: Exception) -> dict | None:
        sources = {
            "/api/parse-statement": ("csv_parse_failed", "CSV 解析失败", "parse_statement"),
            "/api/loan-review": ("loan_review_failed", "贷款初审失败", "loan_review"),
            "/api/post-loan-monitor": ("post_loan_monitor_failed", "贷后监控失败", "post_loan_monitor"),
            "/api/rules-sandbox": ("rule_config_error", "规则沙盒失败", "rules_sandbox"),
            "/api/decision-replay": ("decision_replay_failed", "决策回放失败", "decision_replay"),
        }
        if path.startswith("/api/agent-tasks/") and path.endswith("/resubmit-documents"):
            exception_type, title, source = "material_parse_failed", "材料重审失败", "document_resubmission"
        elif path.startswith("/api/agent-tasks/") and path.endswith("/manual-review"):
            exception_type, title, source = "review_submit_failed", "人工复核提交失败", "manual_review"
        else:
            mapping = sources.get(path)
            if not mapping:
                return None
            exception_type, title, source = mapping

        retry_payload = payload if isinstance(payload, dict) else {}
        parts = path.strip("/").split("/")
        related_task_id = parts[2] if len(parts) >= 4 and parts[0] == "api" and parts[1] == "agent-tasks" else ""
        return create_exception_task(
            exception_type=exception_type,
            title=title,
            detail=str(error),
            source=source,
            report_id=str(retry_payload.get("report_id") or ""),
            related_task_id=related_task_id,
            retry_payload=retry_payload,
            metadata={"path": path},
            audit_file=get_audit_file(),
        )

    def do_OPTIONS(self) -> None:
        self._send_json(200, {"ok": True})

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self._send_json(200, {"ok": True, "service": "bank-agent"})
            return
        if parsed.path == "/api/storage/status":
            self._send_json(200, {"storage": build_storage_status()})
            return
        if parsed.path == "/api/rules-config":
            try:
                self._send_json(200, {"config": load_rule_config()})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/approval-policy":
            try:
                self._send_json(200, {"config": load_approval_policy()})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/approval-policy-versions":
            query = parse_qs(parsed.query)
            raw_limit = (query.get("limit") or [None])[0]
            limit = int(raw_limit) if raw_limit else None
            self._send_json(200, {"versions": list_approval_policy_versions(limit=limit)})
            return
        if parsed.path.startswith("/api/approval-policy-versions/"):
            version_id = parsed.path.rsplit("/", 1)[-1]
            try:
                self._send_json(200, {"approval_policy_version": get_approval_policy_version(version_id)})
            except FileNotFoundError:
                self._send_json(404, {"error": "approval policy version not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/rule-versions":
            query = parse_qs(parsed.query)
            raw_limit = (query.get("limit") or [None])[0]
            limit = int(raw_limit) if raw_limit else None
            self._send_json(200, {"versions": list_rule_versions(limit=limit)})
            return
        if parsed.path == "/api/rule-change-requests":
            query = parse_qs(parsed.query)
            raw_limit = (query.get("limit") or [None])[0]
            limit = int(raw_limit) if raw_limit else None
            try:
                self._send_json(
                    200,
                    {
                        "rule_change_requests": list_rule_change_requests(
                            status=(query.get("status") or [None])[0],
                            limit=limit,
                        )
                    },
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path.startswith("/api/rule-versions/"):
            version_id = parsed.path.rsplit("/", 1)[-1]
            try:
                self._send_json(200, {"rule_version": get_rule_version(version_id)})
            except FileNotFoundError:
                self._send_json(404, {"error": "rule version not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/permission-matrix-versions":
            query = parse_qs(parsed.query)
            raw_limit = (query.get("limit") or [None])[0]
            limit = int(raw_limit) if raw_limit else None
            self._send_json(200, {"versions": list_permission_matrix_versions(limit=limit)})
            return
        if parsed.path.startswith("/api/permission-matrix-versions/"):
            version_id = parsed.path.rsplit("/", 1)[-1]
            try:
                self._send_json(200, {"permission_matrix_version": get_permission_matrix_version(version_id)})
            except FileNotFoundError:
                self._send_json(404, {"error": "permission matrix version not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/reports":
            query = parse_qs(parsed.query)
            self._send_json(
                200,
                {
                    "reports": list_reports(
                        report_type=(query.get("type") or [None])[0],
                        risk_level=(query.get("risk_level") or [None])[0],
                    )
                },
            )
            return
        if parsed.path == "/api/agent-tasks":
            query = parse_qs(parsed.query)
            try:
                self._send_json(
                    200,
                    {
                        "tasks": list_agent_tasks(
                            status=(query.get("status") or [None])[0],
                            reviewer_role=(query.get("reviewer_role") or [None])[0],
                            audit_file=get_audit_file(),
                        )
                    },
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/agent-dashboard":
            query = parse_qs(parsed.query)
            try:
                self._send_json(
                    200,
                    build_agent_dashboard(
                        reviewer_role=(query.get("reviewer_role") or [None])[0],
                        audit_file=get_audit_file(),
                    ),
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/notifications":
            query = parse_qs(parsed.query)
            try:
                self._send_json(
                    200,
                    {
                        "notifications": list_notifications(
                            status=(query.get("status") or [None])[0],
                            reviewer_role=(query.get("reviewer_role") or [None])[0],
                            audit_file=get_audit_file(),
                        )
                    },
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/management-dashboard":
            self._send_json(200, build_management_dashboard(audit_file=get_audit_file()))
            return
        if parsed.path.startswith("/api/approval-packages/"):
            parts = parsed.path.strip("/").split("/")
            application_id = parts[2] if len(parts) in (3, 4) else ""
            try:
                approval_package = build_approval_package(application_id, audit_file=get_audit_file())
                current_user = self._optional_session_user(strict=bool(self.headers.get("X-Session-Token")))
                if current_user and not filter_applications_for_user([approval_package.get("application") or {}], current_user):
                    self._send_json(403, {"error": "application permission denied"})
                    return
                if len(parts) == 4 and parts[3] == "html":
                    self._send_json(
                        200,
                        {
                            "file_name": "%s.html" % approval_package["id"],
                            "html": render_approval_package_html(approval_package),
                        },
                    )
                    return
                if len(parts) == 4 and parts[3] == "pdf":
                    self._send_bytes(
                        200,
                        render_approval_package_pdf(approval_package),
                        "application/pdf",
                        "%s.pdf" % approval_package["id"],
                    )
                    return
                if len(parts) == 3:
                    self._send_json(200, {"approval_package": approval_package})
                    return
                self._send_json(404, {"error": "not found"})
            except FileNotFoundError:
                self._send_json(404, {"error": "approval package not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/exception-tasks":
            query = parse_qs(parsed.query)
            try:
                self._send_json(
                    200,
                    {"exception_tasks": list_exception_tasks(status=(query.get("status") or [None])[0])},
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/permission-matrix":
            try:
                self._send_json(
                    200,
                    {
                        "permission_matrix": view_permission_matrix(),
                        "role_responsibilities": build_role_responsibilities(load_approval_policy()),
                    },
                )
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/users":
            self._send_json(
                200,
                {
                    "users": list_users(),
                    "roles": list_roles(),
                    "departments": list_departments(),
                    "branches": list_branches(),
                },
            )
            return
        if parsed.path == "/api/session/current":
            try:
                self._send_json(200, {"user": self._session_user()})
            except PermissionError as exc:
                self._send_json(401, {"error": str(exc)})
            return
        if parsed.path == "/api/audit-events":
            query = parse_qs(parsed.query)
            sync_audit_events_from_sources()
            self._send_json(
                200,
                {
                    "events": list_audit_events(
                        application_id=(query.get("application_id") or [None])[0],
                        report_id=(query.get("report_id") or [None])[0],
                        task_id=(query.get("task_id") or [None])[0],
                        event_type=(query.get("event_type") or [None])[0],
                    )
                },
            )
            return
        if parsed.path == "/api/applications":
            query = parse_qs(parsed.query)
            try:
                sync_applications_from_reports()
                current_user = self._optional_session_user(strict=bool(self.headers.get("X-Session-Token")))
                applications = list_applications(status=(query.get("status") or [None])[0])
                self._send_json(200, {"applications": filter_applications_for_user(applications, current_user)})
            except PermissionError as exc:
                self._send_json(401, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path == "/api/document-uploads":
            query = parse_qs(parsed.query)
            self._send_json(
                200,
                {
                    "uploads": list_document_uploads(
                        report_id=(query.get("report_id") or [None])[0],
                        task_id=(query.get("task_id") or [None])[0],
                    )
                },
            )
            return
        if parsed.path == "/api/manual-reviews":
            query = parse_qs(parsed.query)
            self._send_json(
                200,
                {
                    "reviews": list_manual_reviews(
                        report_id=(query.get("report_id") or [None])[0],
                        task_id=(query.get("task_id") or [None])[0],
                    )
                },
            )
            return
        if parsed.path.startswith("/api/applications/") and parsed.path.endswith("/timeline"):
            parts = parsed.path.strip("/").split("/")
            lookup_id = parts[2] if len(parts) == 4 else ""
            try:
                sync_applications_from_reports()
                current_user = self._optional_session_user(strict=bool(self.headers.get("X-Session-Token")))
                if current_user:
                    application = get_application(lookup_id)
                    if not filter_applications_for_user([application], current_user):
                        self._send_json(403, {"error": "application permission denied"})
                        return
                self._send_json(200, _timeline_for_application_or_report(lookup_id))
            except FileNotFoundError:
                self._send_json(404, {"error": "application or report not found"})
            except PermissionError as exc:
                self._send_json(401, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path.startswith("/api/applications/"):
            application_id = parsed.path.rsplit("/", 1)[-1]
            try:
                sync_applications_from_reports()
                application = get_application(application_id)
                current_user = self._optional_session_user(strict=bool(self.headers.get("X-Session-Token")))
                if current_user and not filter_applications_for_user([application], current_user):
                    self._send_json(403, {"error": "application permission denied"})
                    return
                self._send_json(200, {"application": application})
            except FileNotFoundError:
                self._send_json(404, {"error": "application not found"})
            except PermissionError as exc:
                self._send_json(401, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        if parsed.path.startswith("/api/reports/"):
            report_id = parsed.path.rsplit("/", 1)[-1]
            try:
                self._send_json(200, get_report(report_id))
            except FileNotFoundError:
                self._send_json(404, {"error": "report not found"})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return
        self._serve_static()

    def do_PUT(self) -> None:
        try:
            if self.path == "/api/rules-config":
                self._send_json(
                    409,
                    {
                        "error": (
                            "direct rule config publish is disabled; "
                            "create a rule change request and approve it before publishing"
                        )
                    },
                )
                return
            if self.path == "/api/approval-policy":
                payload = self._read_json()
                config = payload.get("config") if isinstance(payload, dict) and "config" in payload else payload
                operator = payload.get("operator") if isinstance(payload, dict) else ""
                summary = payload.get("summary") if isinstance(payload, dict) else ""
                previous_config = load_approval_policy()
                saved_config = save_approval_policy(config)
                approval_policy_version = create_approval_policy_version(
                    saved_config,
                    operator=operator or "operator",
                    summary=summary or "审批策略更新",
                    previous_config=previous_config,
                )
                append_audit_event(
                    event_type="approval_policy_updated",
                    title="发布审批策略",
                    detail="审批策略版本 V%s，变更 %s 项" % (
                        approval_policy_version.get("version_number") or "",
                        len(approval_policy_version.get("change_summary") or []),
                    ),
                    actor=operator or "operator",
                    metadata={
                        "approval_policy_version_id": approval_policy_version.get("id"),
                        "version_number": approval_policy_version.get("version_number"),
                        "changed_count": len(approval_policy_version.get("change_summary") or []),
                    },
                    audit_file=get_audit_file(),
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "config": saved_config,
                        "approval_policy_version": summarize_approval_policy_version(approval_policy_version),
                    },
                )
                return
            if self.path == "/api/permission-matrix":
                current_user = self._session_user()
                payload = self._read_json()
                config = payload.get("config") if isinstance(payload, dict) and "config" in payload else payload
                summary = payload.get("summary") if isinstance(payload, dict) else ""
                previous_config = load_permission_matrix()
                saved_config = save_permission_matrix(config)
                operator = current_user.get("name") or current_user.get("id") or "operator"
                permission_matrix_version = create_permission_matrix_version(
                    saved_config,
                    operator=operator,
                    summary=summary or "权限矩阵更新",
                    previous_config=previous_config,
                )
                append_audit_event(
                    event_type="permission_matrix_updated",
                    title="发布权限矩阵",
                    detail="权限矩阵版本 V%s，变更 %s 项" % (
                        permission_matrix_version.get("version_number") or "",
                        len(permission_matrix_version.get("change_summary") or []),
                    ),
                    actor=operator,
                    metadata={
                        "permission_matrix_version_id": permission_matrix_version.get("id"),
                        "version_number": permission_matrix_version.get("version_number"),
                        "changed_count": len(permission_matrix_version.get("change_summary") or []),
                        "operator_user_id": current_user.get("id") or "",
                        "operator_role": current_user.get("role") or "",
                    },
                    audit_file=get_audit_file(),
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "config": saved_config,
                        "permission_matrix": view_permission_matrix(),
                        "role_responsibilities": build_role_responsibilities(load_approval_policy()),
                        "permission_matrix_version": summarize_permission_matrix_version(permission_matrix_version),
                    },
                )
                return
            if self.path.startswith("/api/agent-tasks/"):
                payload = self._read_json()
                task_id = self.path.rsplit("/", 1)[-1]
                user = self._session_user()
                payload = dict(payload) if isinstance(payload, dict) else {}
                payload["current_user_id"] = user["id"]
                self._send_json(200, dict({"ok": True}, **complete_agent_task(task_id, payload)))
                return
            self._send_json(404, {"error": "not found"})
        except PermissionError as exc:
            self._send_json(401, {"error": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except FileNotFoundError:
            self._send_json(404, {"error": "agent task not found"})
        except json.JSONDecodeError:
            self._send_json(400, {"error": "invalid json"})
        except Exception as exc:
            self._send_json(500, {"error": str(exc)})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        payload = {}
        try:
            payload = self._read_json()
            use_ollama = bool(payload.get("use_ollama"))
            if path == "/api/session/login":
                if not isinstance(payload, dict):
                    raise ValueError("login payload must be an object")
                self._send_json(200, create_session(payload.get("user_id")))
                return
            if path == "/api/rule-change-requests":
                if not isinstance(payload, dict):
                    raise ValueError("rule change request payload must be an object")
                user = self._session_user()
                request = create_rule_change_request(
                    payload.get("config"),
                    requester=user.get("name") or user.get("id") or "operator",
                    requester_role=user.get("role") or "",
                    summary=str(payload.get("summary") or "").strip() or "前端提交规则变更申请",
                    impact=str(payload.get("impact") or "").strip(),
                    current_config=load_rule_config(),
                    audit_file=get_audit_file(),
                )
                self._send_json(200, {"ok": True, "rule_change_request": request})
                return
            if path == "/api/parse-statement":
                self._send_json(200, parse_statement_preview(payload))
                return
            if path == "/api/loan-review":
                current_user = self._optional_session_user(strict=False)
                if current_user:
                    payload = dict(payload)
                    payload["owner_user_id"] = current_user.get("id") or ""
                    payload["owner_name"] = current_user.get("name") or ""
                    payload["department_id"] = current_user.get("department_id") or ""
                    payload["department_name"] = current_user.get("department_name") or ""
                    payload["branch_id"] = current_user.get("branch_id") or ""
                    payload["branch_name"] = current_user.get("branch_name") or ""
                rule_version = ensure_rule_version_for_config(load_rule_config())
                approval_policy_version = ensure_approval_policy_version_for_config(load_approval_policy())
                result = run_loan_review(
                    payload,
                    use_ollama=use_ollama,
                    rules_config=rule_version.get("config_snapshot") or load_rule_config(),
                    approval_policy_config=approval_policy_version.get("config_snapshot") or load_approval_policy(),
                )
                _bind_rule_version(result, rule_version)
                _bind_approval_policy_version(result, approval_policy_version)
                record = save_report("loan_review", payload, result)
                result["report_record"] = {
                    "id": record["id"],
                    "created_at": record["created_at"],
                }
                task = create_agent_task_from_report(record)
                if task:
                    result["agent_task"] = task
                result["application"] = upsert_application_from_report(record, task=task, audit_file=get_audit_file())
                self._send_json(200, result)
                return
            if path == "/api/rules-sandbox":
                self._send_json(200, run_rules_sandbox(payload))
                return
            if path == "/api/decision-replay":
                if not isinstance(payload, dict):
                    raise ValueError("decision replay payload must be an object")
                rules_config = payload.get("rules_config") if isinstance(payload.get("rules_config"), dict) else None
                approval_policy_config = (
                    payload.get("approval_policy_config") if isinstance(payload.get("approval_policy_config"), dict) else None
                )
                if payload.get("report_id"):
                    self._send_json(
                        200,
                        {
                            "replay": replay_loan_report(
                                str(payload.get("report_id")),
                                rules_config=rules_config,
                                approval_policy_config=approval_policy_config,
                            )
                        },
                    )
                    return
                raw_report_ids = payload.get("report_ids")
                report_ids = raw_report_ids if isinstance(raw_report_ids, list) else None
                limit = int(payload.get("limit") or 20)
                self._send_json(
                    200,
                    batch_replay_loan_reports(
                        report_ids=report_ids,
                        limit=limit,
                        rules_config=rules_config,
                        approval_policy_config=approval_policy_config,
                    ),
                )
                return
            if path == "/api/post-loan-monitor":
                result = run_post_loan_monitor(payload, use_ollama=use_ollama)
                record = save_report("post_loan_monitor", payload, result)
                result["report_record"] = {
                    "id": record["id"],
                    "created_at": record["created_at"],
                }
                self._send_json(200, result)
                return
            if path.startswith("/api/agent-tasks/") and path.endswith("/remind"):
                parts = path.strip("/").split("/")
                task_id = parts[2] if len(parts) == 4 else ""
                user = self._session_user()
                payload = dict(payload) if isinstance(payload, dict) else {}
                payload["current_user_id"] = user["id"]
                self._send_json(200, dict({"ok": True}, **remind_agent_task(task_id, payload)))
                return
            if path.startswith("/api/agent-tasks/") and path.endswith("/resubmit-documents"):
                parts = path.strip("/").split("/")
                task_id = parts[2] if len(parts) == 4 else ""
                user = self._session_user()
                self._send_json(
                    200,
                    dict(
                        {"ok": True},
                        **resubmit_document_task(
                            task_id,
                            payload.get("document_uploads") if isinstance(payload, dict) else None,
                            current_user_id=user["id"],
                            use_ollama=use_ollama,
                        ),
                    ),
                )
                return
            if path.startswith("/api/agent-tasks/") and path.endswith("/manual-review"):
                parts = path.strip("/").split("/")
                task_id = parts[2] if len(parts) == 4 else ""
                user = self._session_user()
                payload = dict(payload) if isinstance(payload, dict) else {}
                payload["reviewer_user_id"] = user["id"]
                payload["reviewer"] = user["name"]
                payload["reviewer_role"] = user["role"]
                self._send_json(200, dict({"ok": True}, **process_manual_review_task(task_id, payload)))
                return
            if path.startswith("/api/exception-tasks/"):
                parts = path.strip("/").split("/")
                task_id = parts[2] if len(parts) == 4 else ""
                action = parts[3] if len(parts) == 4 else ""
                user = self._session_user()
                comment = str(payload.get("comment") or "").strip() if isinstance(payload, dict) else ""
                if action == "retry":
                    exception_task = retry_exception_task(task_id, actor=user.get("name") or "", comment=comment, audit_file=get_audit_file())
                elif action == "ignore":
                    exception_task = ignore_exception_task(task_id, actor=user.get("name") or "", comment=comment, audit_file=get_audit_file())
                elif action == "escalate":
                    exception_task = escalate_exception_task(task_id, actor=user.get("name") or "", comment=comment, audit_file=get_audit_file())
                else:
                    self._send_json(404, {"error": "not found"})
                    return
                self._send_json(200, {"ok": True, "exception_task": exception_task})
                return
            if path.startswith("/api/rule-change-requests/"):
                parts = path.strip("/").split("/")
                request_id = parts[2] if len(parts) == 4 else ""
                action = parts[3] if len(parts) == 4 else ""
                user = self._session_user()
                comment = str(payload.get("comment") or "").strip() if isinstance(payload, dict) else ""
                if action == "approve":
                    request = approve_rule_change_request(
                        request_id,
                        approver=user.get("name") or user.get("id") or "approver",
                        approver_role=user.get("role") or "",
                        comment=comment,
                        audit_file=get_audit_file(),
                    )
                    self._send_json(200, {"ok": True, "rule_change_request": request})
                    return
                if action == "reject":
                    request = reject_rule_change_request(
                        request_id,
                        reviewer=user.get("name") or user.get("id") or "reviewer",
                        reviewer_role=user.get("role") or "",
                        comment=comment,
                        audit_file=get_audit_file(),
                    )
                    self._send_json(200, {"ok": True, "rule_change_request": request})
                    return
                self._send_json(404, {"error": "not found"})
                return
            if path.startswith("/api/notifications/"):
                parts = path.strip("/").split("/")
                notification_id = parts[2] if len(parts) == 4 else ""
                action = parts[3] if len(parts) == 4 else ""
                user = self._session_user()
                actor = user.get("name") or user.get("id") or "system"
                if action == "read":
                    notification = mark_notification_read(notification_id, actor, audit_file=get_audit_file())
                elif action == "close":
                    notification = close_notification(notification_id, actor, audit_file=get_audit_file())
                else:
                    self._send_json(404, {"error": "not found"})
                    return
                self._send_json(200, {"ok": True, "notification": notification})
                return
            self._send_json(404, {"error": "not found"})
        except PermissionError as exc:
            self._send_json(401, {"error": str(exc)})
        except ValueError as exc:
            exception_task = self._exception_for_error(path, payload, exc)
            response = {"error": str(exc)}
            if exception_task:
                response["exception_task"] = exception_task
            self._send_json(400, response)
        except FileNotFoundError:
            self._send_json(404, {"error": "not found"})
        except json.JSONDecodeError:
            self._send_json(400, {"error": "invalid json"})
        except Exception as exc:
            exception_task = self._exception_for_error(path, payload, exc)
            response = {"error": str(exc)}
            if exception_task:
                response["exception_task"] = exception_task
            self._send_json(500, response)

    def _serve_static(self) -> None:
        raw_path = unquote(self.path.split("?", 1)[0])
        relative = "index.html" if raw_path in ("", "/") else raw_path.lstrip("/")
        target = (FRONTEND_DIR / relative).resolve()
        if FRONTEND_DIR.resolve() not in target.parents and target != FRONTEND_DIR.resolve():
            self._send_json(403, {"error": "forbidden"})
            return
        if not target.is_file():
            self._send_json(404, {"error": "not found"})
            return

        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run bank credit agent MVP server.")
    parser.add_argument("--host", default=os.environ.get("BANK_AGENT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("BANK_AGENT_PORT", "8000")))
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), BankAgentHandler)
    print("Bank Agent MVP running at http://%s:%s" % (args.host, args.port))
    server.serve_forever()


if __name__ == "__main__":
    main()
