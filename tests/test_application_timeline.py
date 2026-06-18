import tempfile
import unittest
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.application_timeline import build_application_timeline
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


def _payload(submitted_documents):
    return {
        "customer": {"name": "timeline-customer"},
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


class ApplicationTimelineTests(unittest.TestCase):
    def test_timeline_collects_reports_tasks_uploads_and_reviews_for_application_chain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            review_file = root / "manual_reviews.json"
            document_index_file = root / "document_uploads.json"
            document_dir = root / "documents"

            initial_payload = _payload(["id_card", "bank_statement", "loan_purpose"])
            initial_result = run_loan_review(initial_payload)
            initial_report = save_report("loan_review", initial_payload, initial_result, report_dir=report_dir)
            document_task = create_agent_task_from_report(initial_report, task_file=task_file)

            resubmission = resubmit_document_task(
                document_task["id"],
                [_document_upload("income_proof"), _document_upload("credit_authorization")],
                current_user_id="customer-manager-a",
                task_file=task_file,
                report_dir=report_dir,
                document_dir=document_dir,
                document_index_file=document_index_file,
            )
            manual_task = resubmission["next_task"]
            child_report = resubmission["new_report"]

            process_manual_review_task(
                manual_task["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "customer-manager-a",
                    "reviewer": "客户经理A",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "documents verified",
                },
                task_file=task_file,
                review_file=review_file,
            )

            timeline = build_application_timeline(
                initial_report["id"],
                report_dir=report_dir,
                task_file=task_file,
                document_index_file=document_index_file,
                review_file=review_file,
            )

            self.assertEqual(timeline["application"]["root_report_id"], initial_report["id"])
            self.assertEqual(timeline["application"]["current_report_id"], child_report["id"])
            self.assertEqual(timeline["application"]["customer_name"], "timeline-customer")
            self.assertEqual({item["id"] for item in timeline["reports"]}, {initial_report["id"], child_report["id"]})
            self.assertEqual({item["id"] for item in timeline["tasks"]}, {document_task["id"], manual_task["id"]})
            self.assertEqual(len(timeline["uploads"]), 2)
            self.assertEqual(len(timeline["manual_reviews"]), 1)

            event_types = [item["event_type"] for item in timeline["timeline"]]
            self.assertEqual(event_types.count("report_created"), 2)
            self.assertEqual(event_types.count("task_created"), 2)
            self.assertEqual(event_types.count("task_done"), 2)
            self.assertEqual(event_types.count("document_uploaded"), 2)
            self.assertEqual(event_types.count("manual_review"), 1)
            self.assertEqual(event_types, [item["event_type"] for item in sorted(timeline["timeline"], key=lambda row: row["sort_key"])])

            child_timeline = build_application_timeline(
                child_report["id"],
                report_dir=report_dir,
                task_file=task_file,
                document_index_file=document_index_file,
                review_file=review_file,
            )
            self.assertEqual(child_timeline["application"]["root_report_id"], initial_report["id"])
            self.assertEqual(
                [item["event_type"] for item in child_timeline["timeline"]],
                event_types,
            )


if __name__ == "__main__":
    unittest.main()
