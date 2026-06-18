import tempfile
import unittest
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.application_store import upsert_application_from_report
from bank_agent.audit_sync import sync_audit_events_from_sources
from bank_agent.audit_store import append_audit_event, list_audit_events
from bank_agent.report_store import save_report
from bank_agent.task_actions import process_manual_review_task, resubmit_document_task
from bank_agent.task_store import create_agent_task_from_report
from tests.test_agent import GOOD_CREDIT_SUMMARY
from tests.test_agent_tasks import _document_upload, _structured_review_opinion


STABLE_STATEMENT = """date,description,amount,type
2026-01-05,Salary,30000,income
2026-01-10,Living expense,-5000,expense
2026-02-05,Salary,30000,income
2026-02-10,Living expense,-5000,expense
2026-03-05,Salary,30000,income
2026-03-10,Living expense,-5000,expense
"""


def _payload(customer_name, submitted_documents):
    return {
        "customer": {"name": customer_name, "customer_id": "CUST-AUDIT-1"},
        "loan_type": "personal",
        "loan": {
            "amount": 100000,
            "annual_rate_percent": 4.8,
            "term_months": 36,
            "monthly_income": 30000,
            "existing_monthly_debt": 0,
        },
        "submitted_documents": submitted_documents,
        "credit_summary": GOOD_CREDIT_SUMMARY,
        "statement_csv": STABLE_STATEMENT,
    }


class AuditStoreTests(unittest.TestCase):
    def test_audit_log_records_application_lifecycle(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            review_file = root / "manual_reviews.json"
            application_file = root / "applications.json"
            audit_file = root / "audit_events.json"

            initial_payload = _payload("audit-customer", ["id_card", "bank_statement", "loan_purpose"])
            initial_result = run_loan_review(initial_payload)
            initial_report = save_report("loan_review", initial_payload, initial_result, report_dir=report_dir)
            document_task = create_agent_task_from_report(initial_report, task_file=task_file)
            application = upsert_application_from_report(
                initial_report,
                task=document_task,
                application_file=application_file,
                audit_file=audit_file,
            )

            initial_events = list_audit_events(application_id=application["application_id"], audit_file=audit_file)
            self.assertEqual(
                [event["event_type"] for event in initial_events],
                ["application_created", "report_created", "task_created", "status_changed"],
            )

            upsert_application_from_report(
                initial_report,
                task=document_task,
                application_file=application_file,
                audit_file=audit_file,
            )
            self.assertEqual(len(list_audit_events(application_id=application["application_id"], audit_file=audit_file)), 4)

            resubmission = resubmit_document_task(
                document_task["id"],
                [_document_upload("income_proof"), _document_upload("credit_authorization")],
                current_user_id="customer-manager-a",
                task_file=task_file,
                report_dir=report_dir,
                document_dir=root / "documents",
                document_index_file=root / "document_uploads.json",
                application_file=application_file,
                audit_file=audit_file,
            )
            manual_task = resubmission["next_task"]

            process_manual_review_task(
                manual_task["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "customer-manager-a",
                    "reviewer": "客户经理A",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "documents checked",
                },
                task_file=task_file,
                review_file=review_file,
                application_file=application_file,
                audit_file=audit_file,
            )

            events = list_audit_events(application_id=application["application_id"], audit_file=audit_file)
            event_types = [event["event_type"] for event in events]
            self.assertEqual(event_types.count("document_uploaded"), 2)
            self.assertIn("document_verification_passed", event_types)
            self.assertIn("task_completed", event_types)
            self.assertIn("manual_review_completed", event_types)
            self.assertEqual(event_types[-1], "status_changed")
            self.assertTrue(all(event["application_id"] == application["application_id"] for event in events))
            self.assertEqual(events, sorted(events, key=lambda item: (item["created_at"], item["id"])))

    def test_audit_events_can_be_filtered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_file = Path(temp_dir) / "audit_events.json"
            first = append_audit_event(
                event_type="report_created",
                title="report",
                application_id="application-a",
                report_id="report-a",
                audit_file=audit_file,
                event_key="report:report-a",
            )
            append_audit_event(
                event_type="task_created",
                title="task",
                application_id="application-a",
                report_id="report-a",
                task_id="task-a",
                audit_file=audit_file,
                event_key="task:task-a",
            )
            duplicate = append_audit_event(
                event_type="report_created",
                title="report",
                application_id="application-a",
                report_id="report-a",
                audit_file=audit_file,
                event_key="report:report-a",
            )

            self.assertEqual(first["id"], duplicate["id"])
            self.assertEqual(len(list_audit_events(audit_file=audit_file)), 2)
            self.assertEqual(len(list_audit_events(event_type="report_created", audit_file=audit_file)), 1)
            self.assertEqual(len(list_audit_events(task_id="task-a", audit_file=audit_file)), 1)
            self.assertEqual(len(list_audit_events(report_id="report-a", audit_file=audit_file)), 2)

    def test_audit_sync_backfills_existing_application_data_without_duplicates(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            application_file = root / "applications.json"
            audit_file = root / "audit_events.json"

            payload = _payload("sync-audit-customer", ["id_card", "bank_statement", "loan_purpose"])
            result = run_loan_review(payload)
            report = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(report, task_file=task_file)
            upsert_application_from_report(report, task=task, application_file=application_file)

            first = sync_audit_events_from_sources(
                report_dir=report_dir,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
            )
            second = sync_audit_events_from_sources(
                report_dir=report_dir,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
            )

            self.assertEqual(len(first), len(second))
            event_types = [event["event_type"] for event in second]
            self.assertIn("application_created", event_types)
            self.assertIn("report_created", event_types)
            self.assertIn("task_created", event_types)


if __name__ == "__main__":
    unittest.main()
