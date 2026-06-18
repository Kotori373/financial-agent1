import json
import os
import tempfile
import unittest
import base64
import sqlite3
from pathlib import Path

import bank_agent.application_store as application_store
from bank_agent.agent import run_loan_review
from bank_agent.application_store import list_applications, upsert_application_from_report
from bank_agent.audit_store import append_audit_event, list_audit_events
from bank_agent.document_store import list_document_uploads, save_document_upload
from bank_agent.exception_store import create_exception_task, list_exception_tasks
from bank_agent.notification_store import close_notification, list_notifications, mark_notification_read
from bank_agent.report_store import get_report, list_reports, save_report
from bank_agent.review_store import list_manual_reviews, save_manual_review
from bank_agent.session_store import create_session, get_session_user
from bank_agent.task_store import create_agent_task_from_report, list_agent_tasks, update_agent_task
from tests.test_agent import GOOD_CREDIT_SUMMARY, LOAN_STATEMENT
from tests.test_agent_tasks import _structured_review_opinion


def _sqlite_row_count(db_file, table_name):
    connection = sqlite3.connect(db_file)
    try:
        return connection.execute(
            "select count(*) from json_records where namespace = ?",
            (table_name,),
        ).fetchone()[0]
    finally:
        connection.close()


def _payload(customer_name):
    return {
        "customer": {"name": customer_name, "customer_id": "CUST-DB-1"},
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


class DatabasePersistenceTests(unittest.TestCase):
    def test_default_sqlite_database_imports_legacy_applications_once(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_file = root / "agent1.sqlite3"
            legacy_file = root / "applications.json"
            legacy_file.write_text(
                json.dumps(
                    [
                        {
                            "application_id": "application-legacy-1",
                            "root_report_id": "loan-review-legacy-1",
                            "report_ids": ["loan-review-legacy-1"],
                            "customer_name": "legacy-customer",
                            "current_status": "approved",
                            "updated_at": "2026-06-18T10:00:00",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            previous_db = os.environ.get("BANK_AGENT_DB_FILE")
            previous_application = os.environ.get("BANK_AGENT_APPLICATION_FILE")
            previous_default_application_file = application_store.DEFAULT_APPLICATION_FILE
            try:
                os.environ["BANK_AGENT_DB_FILE"] = str(db_file)
                os.environ.pop("BANK_AGENT_APPLICATION_FILE", None)
                application_store.DEFAULT_APPLICATION_FILE = legacy_file

                applications = list_applications()
                legacy_file.write_text("[]", encoding="utf-8")
                second_read = list_applications()

                self.assertEqual(_sqlite_row_count(db_file, "applications"), 1)
                self.assertEqual(applications[0]["application_id"], "application-legacy-1")
                self.assertEqual(second_read[0]["application_id"], "application-legacy-1")
            finally:
                application_store.DEFAULT_APPLICATION_FILE = previous_default_application_file
                if previous_db is None:
                    os.environ.pop("BANK_AGENT_DB_FILE", None)
                else:
                    os.environ["BANK_AGENT_DB_FILE"] = previous_db
                if previous_application is None:
                    os.environ.pop("BANK_AGENT_APPLICATION_FILE", None)
                else:
                    os.environ["BANK_AGENT_APPLICATION_FILE"] = previous_application

    def test_application_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_file = root / "agent1.sqlite3"
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"

            payload = _payload("sqlite-application-customer")
            result = run_loan_review(payload)
            report = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(report, task_file=task_file)

            application = upsert_application_from_report(report, task=task, application_file=db_file)
            applications = list_applications(application_file=db_file)

            self.assertTrue(db_file.exists())
            self.assertEqual(_sqlite_row_count(db_file, "applications"), 1)
            self.assertEqual(len(applications), 1)
            self.assertEqual(applications[0]["application_id"], application["application_id"])
            self.assertEqual(applications[0]["customer_name"], "sqlite-application-customer")

    def test_audit_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_file = Path(temp_dir) / "agent1.sqlite3"

            first = append_audit_event(
                event_type="report_created",
                title="report",
                application_id="application-db-a",
                report_id="report-db-a",
                audit_file=db_file,
                event_key="report:report-db-a",
            )
            duplicate = append_audit_event(
                event_type="report_created",
                title="report",
                application_id="application-db-a",
                report_id="report-db-a",
                audit_file=db_file,
                event_key="report:report-db-a",
            )

            self.assertEqual(first["id"], duplicate["id"])
            self.assertEqual(_sqlite_row_count(db_file, "audit_events"), 1)
            self.assertEqual(len(list_audit_events(audit_file=db_file)), 1)
            self.assertEqual(len(list_audit_events(report_id="report-db-a", audit_file=db_file)), 1)

    def test_session_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_file = Path(temp_dir) / "agent1.sqlite3"

            session = create_session("risk-manager-a", session_file=db_file)
            user = get_session_user(session["session_token"], session_file=db_file)

            self.assertTrue(db_file.exists())
            self.assertEqual(_sqlite_row_count(db_file, "sessions"), 1)
            self.assertEqual(user["id"], "risk-manager-a")
            self.assertEqual(user["role"], "risk_reviewer")

    def test_notification_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            app_db_file = root / "applications.sqlite3"
            audit_db_file = root / "audit.sqlite3"
            notification_db_file = root / "notifications.sqlite3"
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"

            payload = _payload("sqlite-notification-customer")
            result = run_loan_review(payload)
            report = save_report("loan_review", payload, result, report_dir=report_dir)
            report["created_at"] = "2026-06-15T12:00:00"
            task = create_agent_task_from_report(report, task_file=task_file)
            upsert_application_from_report(report, task=task, application_file=app_db_file)

            notifications = list_notifications(
                notification_file=notification_db_file,
                task_file=task_file,
                application_file=app_db_file,
                audit_file=audit_db_file,
                now="2026-06-18T12:00:01",
            )
            self.assertEqual(len(notifications), 1)
            self.assertEqual(_sqlite_row_count(notification_db_file, "notifications"), 1)

            read = mark_notification_read(
                notifications[0]["id"],
                "风险经理A",
                notification_file=notification_db_file,
                audit_file=audit_db_file,
            )
            closed = close_notification(
                notifications[0]["id"],
                "风险经理A",
                notification_file=notification_db_file,
                audit_file=audit_db_file,
            )

            self.assertEqual(read["status"], "read")
            self.assertEqual(closed["status"], "closed")
            self.assertEqual(
                list_notifications(
                    status="pending",
                    notification_file=notification_db_file,
                    task_file=task_file,
                    application_file=app_db_file,
                    audit_file=audit_db_file,
                ),
                [],
            )

    def test_agent_task_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_file = root / "agent1.sqlite3"
            report_dir = root / "reports"

            payload = _payload("sqlite-task-customer")
            result = run_loan_review(payload)
            report = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(report, task_file=db_file)
            updated = update_agent_task(task["id"], "done", task_file=db_file)
            tasks = list_agent_tasks(task_file=db_file)

            self.assertEqual(updated["status"], "done")
            self.assertEqual(_sqlite_row_count(db_file, "agent_tasks"), 1)
            self.assertEqual(tasks[0]["id"], task["id"])

    def test_report_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_file = Path(temp_dir) / "agent1.sqlite3"

            payload = _payload("sqlite-report-customer")
            result = run_loan_review(payload)
            report = save_report("loan_review", payload, result, report_dir=db_file)
            summaries = list_reports(report_type="loan_review", report_dir=db_file)
            detail = get_report(report["id"], report_dir=db_file)

            self.assertEqual(_sqlite_row_count(db_file, "reports"), 1)
            self.assertEqual(summaries[0]["id"], report["id"])
            self.assertEqual(detail["customer_name"], "sqlite-report-customer")

    def test_manual_review_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_file = Path(temp_dir) / "agent1.sqlite3"
            task = {
                "id": "agent-task-sqlite-review",
                "report_id": "loan-review-sqlite-review",
                "customer_name": "sqlite-review-customer",
                "risk_level": "中风险",
                "approval_role": "risk_reviewer",
                "assignee_role": "风险经理",
            }

            review = save_manual_review(
                task,
                decision="approved",
                reviewer="风险经理A",
                comment="checked",
                structured_opinion=_structured_review_opinion(),
                review_file=db_file,
            )
            reviews = list_manual_reviews(report_id="loan-review-sqlite-review", review_file=db_file)

            self.assertEqual(_sqlite_row_count(db_file, "manual_reviews"), 1)
            self.assertEqual(reviews[0]["id"], review["id"])

    def test_document_upload_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            db_file = root / "agent1.sqlite3"

            upload = save_document_upload(
                report_id="loan-review-sqlite-document",
                task_id="agent-task-sqlite-document",
                document_code="bank_statement",
                file_name="statement.csv",
                content_type="text/csv",
                content_base64=base64.b64encode(b"date,description,amount,type\n").decode("ascii"),
                document_dir=root / "documents",
                index_file=db_file,
            )
            uploads = list_document_uploads(report_id="loan-review-sqlite-document", index_file=db_file)

            self.assertEqual(_sqlite_row_count(db_file, "document_uploads"), 1)
            self.assertEqual(uploads[0]["id"], upload["id"])

    def test_exception_store_can_use_sqlite_database(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_file = Path(temp_dir) / "agent1.sqlite3"
            audit_file = Path(temp_dir) / "audit.sqlite3"

            task = create_exception_task(
                exception_type="csv_parse_failed",
                title="CSV parse failed",
                detail="missing date",
                source="parse_statement",
                exception_file=db_file,
                audit_file=audit_file,
            )
            tasks = list_exception_tasks(exception_file=db_file)

            self.assertEqual(_sqlite_row_count(db_file, "exception_tasks"), 1)
            self.assertEqual(tasks[0]["id"], task["id"])


if __name__ == "__main__":
    unittest.main()
