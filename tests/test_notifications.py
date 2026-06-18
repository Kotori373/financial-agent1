import tempfile
import unittest
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.application_store import upsert_application_from_report
from bank_agent.audit_store import list_audit_events
from bank_agent.notification_store import close_notification, list_notifications, mark_notification_read
from bank_agent.report_store import save_report
from bank_agent.task_actions import remind_agent_task
from bank_agent.task_store import create_agent_task_from_report
from tests.test_agent import GOOD_CREDIT_SUMMARY, LOAN_STATEMENT


def _payload(customer_name):
    return {
        "customer": {"name": customer_name},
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


class NotificationStoreTests(unittest.TestCase):
    def test_overdue_task_generates_notification_and_preserves_status_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            application_file = root / "applications.json"
            audit_file = root / "audit_events.json"
            notification_file = root / "notifications.json"

            payload = _payload("notification-customer")
            result = run_loan_review(payload)
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            record["created_at"] = "2026-06-15T12:00:00"
            task = create_agent_task_from_report(record, task_file=task_file)
            application = upsert_application_from_report(record, task=task, application_file=application_file)

            notifications = list_notifications(
                notification_file=notification_file,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
                now="2026-06-18T12:00:01",
            )

            self.assertEqual(len(notifications), 1)
            notification = notifications[0]
            self.assertEqual(notification["type"], "task_overdue")
            self.assertEqual(notification["status"], "pending")
            self.assertEqual(notification["severity"], "high")
            self.assertEqual(notification["task_id"], task["id"])
            self.assertEqual(notification["application_id"], application["application_id"])
            self.assertEqual(notification["assignee_role_code"], "customer_manager")
            self.assertEqual(notification["reminder_count"], 0)
            self.assertIn("sms", notification["delivery_channels"])
            self.assertEqual(
                list_audit_events(event_type="notification_created", audit_file=audit_file)[0]["task_id"],
                task["id"],
            )

            read = mark_notification_read(
                notification["id"],
                "客户经理A",
                notification_file=notification_file,
                audit_file=audit_file,
            )
            self.assertEqual(read["status"], "read")
            self.assertEqual(read["read_by"], "客户经理A")
            self.assertTrue(read["read_at"])
            self.assertEqual(
                list_audit_events(event_type="notification_read", audit_file=audit_file)[0]["actor"],
                "客户经理A",
            )

            synced = list_notifications(
                notification_file=notification_file,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
                now="2026-06-18T12:10:00",
            )
            self.assertEqual(synced[0]["status"], "read")

            closed = close_notification(
                notification["id"],
                "客户经理A",
                notification_file=notification_file,
                audit_file=audit_file,
            )
            self.assertEqual(closed["status"], "closed")
            self.assertEqual(
                list_audit_events(event_type="notification_closed", audit_file=audit_file)[0]["actor"],
                "客户经理A",
            )
            self.assertEqual(
                list_notifications(status="pending", notification_file=notification_file, task_file=task_file, audit_file=audit_file),
                [],
            )

    def test_reminder_updates_overdue_notification_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            application_file = root / "applications.json"
            audit_file = root / "audit_events.json"
            notification_file = root / "notifications.json"

            payload = _payload("reminded-notification")
            result = run_loan_review(payload)
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            record["created_at"] = "2026-06-15T12:00:00"
            task = create_agent_task_from_report(record, task_file=task_file)
            upsert_application_from_report(record, task=task, application_file=application_file)
            list_notifications(
                notification_file=notification_file,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
                now="2026-06-18T12:00:01",
            )

            remind_agent_task(
                task["id"],
                {"current_user_id": "customer-manager-a", "comment": "请今天处理"},
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
            )
            notifications = list_notifications(
                status="reminded",
                notification_file=notification_file,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
                now="2026-06-18T12:10:00",
            )

            self.assertEqual(len(notifications), 1)
            notification = notifications[0]
            self.assertEqual(notification["type"], "task_overdue")
            self.assertEqual(notification["status"], "reminded")
            self.assertEqual(notification["reminder_count"], 1)
            self.assertEqual(notification["last_reminded_by"], "客户经理A")
            self.assertEqual(notification["reminder_history"][0]["comment"], "请今天处理")
            self.assertEqual(
                list_audit_events(event_type="notification_reminded", audit_file=audit_file)[0]["task_id"],
                task["id"],
            )

    def test_notifications_can_be_scoped_by_reviewer_role(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            audit_file = root / "audit_events.json"
            notification_file = root / "notifications.json"

            payload = _payload("role-scoped-notification")
            result = run_loan_review(payload)
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            record["created_at"] = "2026-06-15T12:00:00"
            create_agent_task_from_report(record, task_file=task_file)

            customer_notifications = list_notifications(
                reviewer_role="customer_manager",
                notification_file=notification_file,
                task_file=task_file,
                audit_file=audit_file,
                now="2026-06-18T12:00:01",
            )
            risk_notifications = list_notifications(
                reviewer_role="risk_reviewer",
                notification_file=notification_file,
                task_file=task_file,
                audit_file=audit_file,
                now="2026-06-18T12:00:01",
            )

            self.assertEqual(len(customer_notifications), 1)
            self.assertEqual(risk_notifications, [])


if __name__ == "__main__":
    unittest.main()
