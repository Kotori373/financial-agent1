import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from bank_agent.application_store import upsert_application_from_report
from bank_agent.audit_store import list_audit_events
from bank_agent.exception_store import create_exception_task, list_exception_tasks
from bank_agent.permission_matrix import load_permission_matrix
from bank_agent.server import BankAgentHandler
from bank_agent.task_store import create_agent_task_from_report, list_agent_tasks
from tests.test_agent_tasks import _approval_record, _structured_review_opinion


@contextmanager
def _temporary_bank_agent_env(root: Path):
    keys = {
        "BANK_AGENT_TASK_FILE": root / "agent_tasks.json",
        "BANK_AGENT_REPORT_DIR": root / "reports",
        "BANK_AGENT_APPLICATION_FILE": root / "applications.json",
        "BANK_AGENT_AUDIT_FILE": root / "audit_events.json",
        "BANK_AGENT_REVIEW_FILE": root / "manual_reviews.json",
        "BANK_AGENT_EXCEPTION_FILE": root / "exception_tasks.json",
        "BANK_AGENT_SESSION_FILE": root / "sessions.json",
        "BANK_AGENT_USER_FILE": root / "users.json",
        "BANK_AGENT_PERMISSION_MATRIX_FILE": root / "permission_matrix.json",
        "BANK_AGENT_PERMISSION_MATRIX_VERSION_FILE": root / "permission_matrix_versions.json",
    }
    previous = {key: os.environ.get(key) for key in keys}
    try:
        keys["BANK_AGENT_PERMISSION_MATRIX_FILE"].write_text(
            json.dumps(
                {
                    "version": 1,
                    "roles": load_permission_matrix()["roles"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        keys["BANK_AGENT_REPORT_DIR"].mkdir(parents=True, exist_ok=True)
        keys["BANK_AGENT_USER_FILE"].write_text(
            json.dumps(
                {
                    "roles": [
                        {"role": "customer_manager", "label": "客户经理", "data_scope": "own"},
                        {"role": "risk_reviewer", "label": "风险经理", "data_scope": "assigned"},
                        {"role": "branch_manager", "label": "分行主管", "data_scope": "branch"},
                        {"role": "compliance_reviewer", "label": "合规复核", "data_scope": "assigned"},
                    ],
                    "branches": [{"id": "branch-shanghai", "name": "上海分行"}],
                    "departments": [
                        {"id": "dept-retail", "name": "零售信贷部", "branch_id": "branch-shanghai"},
                        {"id": "dept-risk", "name": "风险管理部", "branch_id": "branch-shanghai"},
                    ],
                    "users": [
                        {
                            "id": "customer-manager-a",
                            "name": "客户经理A",
                            "role": "customer_manager",
                            "department_id": "dept-retail",
                        },
                        {
                            "id": "risk-manager-a",
                            "name": "风险经理A",
                            "role": "risk_reviewer",
                            "department_id": "dept-risk",
                        },
                        {
                            "id": "branch-manager-a",
                            "name": "分行主管A",
                            "role": "branch_manager",
                            "department_id": "dept-risk",
                        },
                        {
                            "id": "compliance-reviewer-a",
                            "name": "合规专员A",
                            "role": "compliance_reviewer",
                            "department_id": "dept-risk",
                        },
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        for key, value in keys.items():
            os.environ[key] = str(value)
        yield keys
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@contextmanager
def _running_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), BankAgentHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%s" % server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _json_request(base_url, path, payload=None, method="GET", token=""):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        base_url + path,
        data=body,
        method=method,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    if token:
        request.add_header("X-Session-Token", token)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class ServerSessionTests(unittest.TestCase):
    def test_applications_are_scoped_by_current_user_data_permission(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root) as paths:
                applications = [
                    {
                        "application_id": "application-owned",
                        "root_report_id": "loan-review-owned",
                        "report_ids": ["loan-review-owned"],
                        "customer_name": "客户甲",
                        "owner_user_id": "customer-manager-a",
                        "owner_name": "客户经理A",
                        "branch_id": "branch-shanghai",
                        "department_id": "dept-retail",
                        "current_status": "approved",
                        "current_status_label": "已通过",
                        "current_task_id": "",
                        "assigned_reviewer": "",
                        "updated_at": "2026-06-18T09:00:00",
                    },
                    {
                        "application_id": "application-risk",
                        "root_report_id": "loan-review-risk",
                        "report_ids": ["loan-review-risk"],
                        "customer_name": "客户乙",
                        "owner_user_id": "customer-manager-b",
                        "owner_name": "客户经理B",
                        "branch_id": "branch-shanghai",
                        "department_id": "dept-retail",
                        "current_status": "manual_review_required",
                        "current_status_label": "待人工复核",
                        "current_task_id": "agent-task-risk",
                        "assigned_reviewer": "风险经理",
                        "updated_at": "2026-06-18T10:00:00",
                    },
                ]
                paths["BANK_AGENT_APPLICATION_FILE"].write_text(
                    json.dumps(applications, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                paths["BANK_AGENT_TASK_FILE"].write_text(
                    json.dumps(
                        [
                            {
                                "id": "agent-task-risk",
                                "report_id": "loan-review-risk",
                                "status": "open",
                                "task_type": "manual_review",
                                "assignee_role": "风险经理",
                                "approval_role": "risk_reviewer",
                            }
                        ],
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

                with _running_server() as base_url:
                    _, customer_login = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "customer-manager-a"},
                        method="POST",
                    )
                    customer_status, customer_payload = _json_request(
                        base_url,
                        "/api/applications",
                        token=customer_login["session_token"],
                    )
                    _, risk_login = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "risk-manager-a"},
                        method="POST",
                    )
                    risk_status, risk_payload = _json_request(
                        base_url,
                        "/api/applications",
                        token=risk_login["session_token"],
                    )
                    _, branch_login = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "branch-manager-a"},
                        method="POST",
                    )
                    branch_status, branch_payload = _json_request(
                        base_url,
                        "/api/applications",
                        token=branch_login["session_token"],
                    )
                    denied_status, denied_payload = _json_request(
                        base_url,
                        "/api/applications/application-risk",
                        token=customer_login["session_token"],
                    )

                self.assertEqual(customer_status, 200)
                self.assertEqual([item["application_id"] for item in customer_payload["applications"]], ["application-owned"])
                self.assertEqual(risk_status, 200)
                self.assertEqual([item["application_id"] for item in risk_payload["applications"]], ["application-risk"])
                self.assertEqual(branch_status, 200)
                self.assertEqual(
                    [item["application_id"] for item in branch_payload["applications"]],
                    ["application-risk", "application-owned"],
                )
                self.assertEqual(denied_status, 403)
                self.assertIn("permission", denied_payload["error"])

    def test_permission_matrix_can_be_loaded_by_frontend(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                with _running_server() as base_url:
                    status, payload = _json_request(base_url, "/api/permission-matrix")

                self.assertEqual(status, 200)
                self.assertEqual(payload["permission_matrix"]["version"], 1)
                self.assertTrue(
                    any(role["role"] == "risk_reviewer" for role in payload["permission_matrix"]["roles"])
                )
                self.assertTrue(
                    any(role["role"] == "risk_reviewer" for role in payload["role_responsibilities"])
                )
                self.assertIn("dispatch_triggers", payload["role_responsibilities"][0])

    def test_permission_matrix_update_requires_session_token(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                config = load_permission_matrix()

                with _running_server() as base_url:
                    status, payload = _json_request(
                        base_url,
                        "/api/permission-matrix",
                        {"config": config},
                        method="PUT",
                    )

                self.assertEqual(status, 401)
                self.assertIn("session token", payload["error"])
                self.assertEqual(load_permission_matrix(root / "permission_matrix.json")["roles"], config["roles"])

    def test_permission_matrix_update_publishes_version_and_audit_event(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                config = load_permission_matrix(root / "permission_matrix.json")
                config["roles"]["risk_reviewer"]["actions"].remove("remind_task")

                with _running_server() as base_url:
                    _, login_payload = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "risk-manager-a"},
                        method="POST",
                    )
                    update_status, update_payload = _json_request(
                        base_url,
                        "/api/permission-matrix",
                        {"config": config, "summary": "remove risk reminder"},
                        method="PUT",
                        token=login_payload["session_token"],
                    )
                    list_status, list_payload = _json_request(base_url, "/api/permission-matrix-versions?limit=10")
                    detail_status, detail_payload = _json_request(
                        base_url,
                        "/api/permission-matrix-versions/%s" % update_payload["permission_matrix_version"]["id"],
                    )

                self.assertEqual(update_status, 200)
                self.assertEqual(update_payload["permission_matrix_version"]["id"], "permission-matrix-version-000001")
                self.assertEqual(update_payload["permission_matrix_version"]["operator"], login_payload["user"]["name"])
                self.assertFalse(
                    any(
                        action["code"] == "remind_task"
                        for role in update_payload["permission_matrix"]["roles"]
                        if role["role"] == "risk_reviewer"
                        for action in role["actions"]
                    )
                )
                self.assertEqual(list_status, 200)
                self.assertEqual([item["id"] for item in list_payload["versions"]], ["permission-matrix-version-000001"])
                self.assertEqual(detail_status, 200)
                self.assertEqual(detail_payload["permission_matrix_version"]["summary"], "remove risk reminder")

                events = list_audit_events(event_type="permission_matrix_updated", audit_file=root / "audit_events.json")
                self.assertEqual(len(events), 1)
                self.assertEqual(events[0]["actor"], login_payload["user"]["name"])
                self.assertEqual(events[0]["metadata"]["permission_matrix_version_id"], "permission-matrix-version-000001")
                self.assertEqual(events[0]["metadata"]["changed_count"], 1)

    def test_sensitive_task_routes_require_session_token(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                record = _approval_record("loan-review-http-session-required")
                task = create_agent_task_from_report(record)
                upsert_application_from_report(record, task=task)

                with _running_server() as base_url:
                    status, payload = _json_request(
                        base_url,
                        "/api/agent-tasks/%s/manual-review" % task["id"],
                        {"decision": "approved", "comment": "no token"},
                        method="POST",
                    )

                self.assertEqual(status, 401)
                self.assertIn("session token", payload["error"])
                remaining_tasks = list_agent_tasks()
                self.assertEqual([item["id"] for item in remaining_tasks], [task["id"]])
                self.assertNotEqual(remaining_tasks[0]["status"], "done")

    def test_manual_review_uses_session_user_instead_of_payload_user(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                record = _approval_record("loan-review-http-session-user")
                task = create_agent_task_from_report(record)
                upsert_application_from_report(record, task=task)

                with _running_server() as base_url:
                    login_status, login_payload = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "risk-manager-a"},
                        method="POST",
                    )
                    token = login_payload["session_token"]
                    review_status, review_payload = _json_request(
                        base_url,
                        "/api/agent-tasks/%s/manual-review" % task["id"],
                        {
                            "decision": "approved",
                            "reviewer_user_id": "customer-manager-a",
                            "reviewer": "客户经理A",
                            "reviewer_role": "customer_manager",
                            "structured_opinion": _structured_review_opinion(),
                            "comment": "payload is forged, token is risk manager",
                        },
                        method="POST",
                        token=token,
                    )

                self.assertEqual(login_status, 200)
                self.assertEqual(review_status, 200)
                self.assertEqual(review_payload["review"]["reviewer_user_id"], "risk-manager-a")
                self.assertEqual(review_payload["review"]["reviewer_role"], "risk_reviewer")
                self.assertEqual(review_payload["review"]["reviewer"], "风险经理A")

    def test_complete_task_uses_session_user_instead_of_payload_user(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                record = _approval_record("loan-review-http-complete-session-user")
                task = create_agent_task_from_report(record)
                upsert_application_from_report(record, task=task)

                with _running_server() as base_url:
                    _, login_payload = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "risk-manager-a"},
                        method="POST",
                    )
                    status, payload = _json_request(
                        base_url,
                        "/api/agent-tasks/%s" % task["id"],
                        {"status": "done", "current_user_id": "customer-manager-a"},
                        method="PUT",
                        token=login_payload["session_token"],
                    )

                self.assertEqual(status, 200)
                self.assertEqual(payload["task"]["status"], "done")
                self.assertEqual(payload["actor"]["id"], "risk-manager-a")
                self.assertEqual(list_agent_tasks(status="open"), [])

    def test_remind_overdue_task_uses_session_user(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                record = _approval_record("loan-review-http-remind-session-user")
                record["created_at"] = "2026-06-15T12:00:00"
                task = create_agent_task_from_report(record)
                upsert_application_from_report(record, task=task)
                list_agent_tasks(status="overdue", now="2026-06-18T12:00:01")

                with _running_server() as base_url:
                    _, login_payload = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "risk-manager-a"},
                        method="POST",
                    )
                    status, payload = _json_request(
                        base_url,
                        "/api/agent-tasks/%s/remind" % task["id"],
                        {"comment": "HTTP reminder"},
                        method="POST",
                        token=login_payload["session_token"],
                    )

                self.assertEqual(status, 200)
                self.assertTrue(payload["reminded"])
                self.assertEqual(payload["event"]["actor"], "风险经理A")
                self.assertEqual(payload["event"]["metadata"]["comment"], "HTTP reminder")

    def test_exception_tasks_can_be_listed_and_ignored_over_http(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                task = create_exception_task(
                    exception_type="csv_parse_failed",
                    title="CSV 解析失败",
                    detail="bad csv",
                    source="parse_statement",
                    exception_file=root / "exception_tasks.json",
                    audit_file=root / "audit_events.json",
                )

                with _running_server() as base_url:
                    list_status, list_payload = _json_request(base_url, "/api/exception-tasks?status=open")
                    _, login_payload = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "risk-manager-a"},
                        method="POST",
                    )
                    action_status, action_payload = _json_request(
                        base_url,
                        "/api/exception-tasks/%s/ignore" % task["id"],
                        {"comment": "测试异常忽略"},
                        method="POST",
                        token=login_payload["session_token"],
                    )

                self.assertEqual(list_status, 200)
                self.assertEqual([item["id"] for item in list_payload["exception_tasks"]], [task["id"]])
                self.assertEqual(action_status, 200)
                self.assertEqual(action_payload["exception_task"]["status"], "ignored")
                self.assertEqual(list_exception_tasks(status="open", exception_file=root / "exception_tasks.json"), [])
                events = list_audit_events(event_type="exception_ignored", audit_file=root / "audit_events.json")
                self.assertEqual(events[0]["actor"], "风险经理A")

    def test_parse_statement_failure_creates_exception_task(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_bank_agent_env(root):
                with _running_server() as base_url:
                    status, payload = _json_request(
                        base_url,
                        "/api/parse-statement",
                        {"statement_csv": "date,description,amount,type\n2026-01-01,Bad,abc,income\n"},
                        method="POST",
                    )

                self.assertEqual(status, 400)
                self.assertIn("exception_task", payload)
                tasks = list_exception_tasks(exception_file=root / "exception_tasks.json")
                self.assertEqual(len(tasks), 1)
                self.assertEqual(tasks[0]["exception_type"], "csv_parse_failed")
                self.assertEqual(tasks[0]["source"], "parse_statement")


if __name__ == "__main__":
    unittest.main()
