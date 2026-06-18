import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.application_store import upsert_application_from_report
from bank_agent.report_store import save_report
from bank_agent.task_store import create_agent_task_from_report
from tests.test_agent import GOOD_CREDIT_SUMMARY, LOAN_STATEMENT
from tests.test_server_session import _json_request, _running_server


@contextmanager
def _notification_env(root: Path):
    keys = {
        "BANK_AGENT_REPORT_DIR": root / "reports",
        "BANK_AGENT_TASK_FILE": root / "agent_tasks.json",
        "BANK_AGENT_APPLICATION_FILE": root / "applications.json",
        "BANK_AGENT_AUDIT_FILE": root / "audit_events.json",
        "BANK_AGENT_NOTIFICATION_FILE": root / "notifications.json",
        "BANK_AGENT_REVIEW_FILE": root / "manual_reviews.json",
    }
    previous = {key: os.environ.get(key) for key in keys}
    try:
        keys["BANK_AGENT_REPORT_DIR"].mkdir(parents=True, exist_ok=True)
        for key, value in keys.items():
            os.environ[key] = str(value)
        yield keys
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _payload():
    return {
        "customer": {"name": "server-notification-customer"},
        "loan_type": "personal",
        "loan": {
            "amount": 200000,
            "annual_rate_percent": 4.8,
            "term_months": 36,
            "monthly_income": 18000,
            "existing_monthly_debt": 2000,
        },
        "submitted_documents": ["id_card", "bank_statement", "loan_purpose"],
        "credit_summary": GOOD_CREDIT_SUMMARY,
        "statement_csv": LOAN_STATEMENT,
    }


class ServerNotificationTests(unittest.TestCase):
    def test_notifications_can_be_listed_read_and_closed_over_http(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _notification_env(root) as paths:
                payload = _payload()
                result = run_loan_review(payload)
                record = save_report("loan_review", payload, result, report_dir=paths["BANK_AGENT_REPORT_DIR"])
                record["created_at"] = "2026-06-15T12:00:00"
                task = create_agent_task_from_report(record, task_file=paths["BANK_AGENT_TASK_FILE"])
                upsert_application_from_report(
                    record,
                    task=task,
                    application_file=paths["BANK_AGENT_APPLICATION_FILE"],
                    audit_file=paths["BANK_AGENT_AUDIT_FILE"],
                )

                with _running_server() as base_url:
                    list_status, list_payload = _json_request(base_url, "/api/notifications?status=pending")
                    notification_id = list_payload["notifications"][0]["id"]
                    no_token_status, no_token_payload = _json_request(
                        base_url,
                        "/api/notifications/%s/read" % notification_id,
                        {},
                        method="POST",
                    )
                    _, login_payload = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "customer-manager-a"},
                        method="POST",
                    )
                    read_status, read_payload = _json_request(
                        base_url,
                        "/api/notifications/%s/read" % notification_id,
                        {},
                        method="POST",
                        token=login_payload["session_token"],
                    )
                    close_status, close_payload = _json_request(
                        base_url,
                        "/api/notifications/%s/close" % notification_id,
                        {},
                        method="POST",
                        token=login_payload["session_token"],
                    )

        self.assertEqual(list_status, 200)
        self.assertEqual(list_payload["notifications"][0]["type"], "task_overdue")
        self.assertEqual(list_payload["notifications"][0]["status"], "pending")
        self.assertEqual(no_token_status, 401)
        self.assertIn("session token", no_token_payload["error"])
        self.assertEqual(read_status, 200)
        self.assertEqual(read_payload["notification"]["status"], "read")
        self.assertEqual(close_status, 200)
        self.assertEqual(close_payload["notification"]["status"], "closed")

    def test_task_reminder_marks_notification_reminded_over_http(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _notification_env(root) as paths:
                payload = _payload()
                result = run_loan_review(payload)
                record = save_report("loan_review", payload, result, report_dir=paths["BANK_AGENT_REPORT_DIR"])
                record["created_at"] = "2026-06-15T12:00:00"
                task = create_agent_task_from_report(record, task_file=paths["BANK_AGENT_TASK_FILE"])
                upsert_application_from_report(
                    record,
                    task=task,
                    application_file=paths["BANK_AGENT_APPLICATION_FILE"],
                    audit_file=paths["BANK_AGENT_AUDIT_FILE"],
                )

                with _running_server() as base_url:
                    _json_request(base_url, "/api/notifications?status=pending")
                    _, login_payload = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "customer-manager-a"},
                        method="POST",
                    )
                    remind_status, remind_payload = _json_request(
                        base_url,
                        "/api/agent-tasks/%s/remind" % task["id"],
                        {"comment": "HTTP 催办"},
                        method="POST",
                        token=login_payload["session_token"],
                    )
                    list_status, list_payload = _json_request(base_url, "/api/notifications?status=reminded")

        self.assertEqual(remind_status, 200)
        self.assertTrue(remind_payload["reminded"])
        self.assertEqual(list_status, 200)
        self.assertEqual(len(list_payload["notifications"]), 1)
        self.assertEqual(list_payload["notifications"][0]["task_id"], task["id"])
        self.assertEqual(list_payload["notifications"][0]["reminder_count"], 1)


if __name__ == "__main__":
    unittest.main()
