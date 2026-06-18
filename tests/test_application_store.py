import tempfile
import unittest
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.application_store import (
    get_application,
    list_applications,
    sync_applications_from_reports,
    upsert_application_from_report,
)
from bank_agent.report_store import save_report
from bank_agent.task_actions import process_manual_review_task, resubmit_document_task
from bank_agent.task_store import create_agent_task_from_report
from tests.test_agent import GOOD_CREDIT_SUMMARY
from tests.test_agent_tasks import _document_upload, _structured_review_opinion


COMPLETE_DOCUMENTS = [
    "id_card",
    "income_proof",
    "credit_authorization",
    "bank_statement",
    "loan_purpose",
]

STABLE_STATEMENT = """date,description,amount,type
2026-01-05,Salary,30000,income
2026-01-10,Living expense,-5000,expense
2026-02-05,Salary,30000,income
2026-02-10,Living expense,-5000,expense
2026-03-05,Salary,30000,income
2026-03-10,Living expense,-5000,expense
"""


def _payload(customer_name, submitted_documents, credit_summary=None):
    return {
        "customer": {"name": customer_name, "customer_id": "CUST-APP-1"},
        "loan_type": "personal",
        "loan": {
            "amount": 100000,
            "annual_rate_percent": 4.8,
            "term_months": 36,
            "monthly_income": 30000,
            "existing_monthly_debt": 0,
        },
        "submitted_documents": submitted_documents,
        "credit_summary": credit_summary or GOOD_CREDIT_SUMMARY,
        "statement_csv": STABLE_STATEMENT,
    }


class ApplicationStoreTests(unittest.TestCase):
    def test_application_master_tracks_report_chain_and_manual_review_result(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            review_file = root / "manual_reviews.json"
            application_file = root / "applications.json"

            initial_payload = _payload("application-customer", ["id_card", "bank_statement", "loan_purpose"])
            initial_result = run_loan_review(initial_payload)
            initial_report = save_report("loan_review", initial_payload, initial_result, report_dir=report_dir)
            document_task = create_agent_task_from_report(initial_report, task_file=task_file)
            application = upsert_application_from_report(
                initial_report,
                task=document_task,
                application_file=application_file,
            )

            self.assertEqual(application["root_report_id"], initial_report["id"])
            self.assertEqual(application["current_report_id"], initial_report["id"])
            self.assertEqual(application["current_status"], "waiting_documents")
            self.assertEqual(application["current_task_id"], document_task["id"])
            self.assertEqual(application["customer_name"], "application-customer")
            self.assertEqual(application["customer_id"], "CUST-APP-1")
            self.assertEqual(application["loan_amount"], 100000)
            self.assertEqual(application["report_ids"], [initial_report["id"]])

            resubmission = resubmit_document_task(
                document_task["id"],
                [_document_upload("income_proof"), _document_upload("credit_authorization")],
                current_user_id="customer-manager-a",
                task_file=task_file,
                report_dir=report_dir,
                document_dir=root / "documents",
                document_index_file=root / "document_uploads.json",
                application_file=application_file,
            )
            child_report = resubmission["new_report"]
            manual_task = resubmission["next_task"]
            updated = resubmission["application"]

            self.assertEqual(updated["application_id"], application["application_id"])
            self.assertEqual(updated["current_report_id"], child_report["id"])
            self.assertEqual(updated["current_status"], "manual_review_required")
            self.assertEqual(updated["current_task_id"], manual_task["id"])
            self.assertEqual(updated["report_ids"], [initial_report["id"], child_report["id"]])

            review_response = process_manual_review_task(
                manual_task["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "customer-manager-a",
                    "reviewer": "客户经理A",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "approved after checking documents",
                },
                task_file=task_file,
                review_file=review_file,
                application_file=application_file,
            )

            final_application = review_response["application"]
            self.assertEqual(final_application["application_id"], application["application_id"])
            self.assertEqual(final_application["current_status"], "approved")
            self.assertEqual(final_application["last_review_id"], review_response["review"]["id"])
            self.assertEqual(list_applications(status="approved", application_file=application_file)[0]["application_id"], application["application_id"])
            approved_detail = get_application(
                application["application_id"],
                application_file=application_file,
                task_file=task_file,
            )
            self.assertEqual(approved_detail["current_status"], "approved")
            self.assertEqual(approved_detail["workflow_summary"]["next_owner"], "无")
            self.assertEqual(approved_detail["workflow_summary"]["blocked_at"], "")
            self.assertEqual(approved_detail["workflow_summary"]["recommended_action"], "申请已通过，当前无待办")

    def test_sync_applications_from_reports_backfills_existing_report_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            review_file = root / "manual_reviews.json"
            application_file = root / "applications.json"

            bad_credit = dict(GOOD_CREDIT_SUMMARY)
            bad_credit["score"] = 580
            payload = _payload("backfill-customer", COMPLETE_DOCUMENTS, bad_credit)
            result = run_loan_review(payload)
            report = save_report("loan_review", payload, result, report_dir=report_dir)
            manual_task = create_agent_task_from_report(report, task_file=task_file)
            process_manual_review_task(
                manual_task["id"],
                {
                    "decision": "rejected",
                    "reviewer_user_id": "risk-manager-a",
                    "reviewer": "风险经理A",
                    "reviewer_role": "risk_reviewer",
                    "structured_opinion": _structured_review_opinion(
                        income_authenticity="failed",
                        credit_consistency="failed",
                        document_completeness="complete",
                        loan_purpose_reasonableness="concern",
                    ),
                    "comment": "credit score below policy",
                },
                task_file=task_file,
                review_file=review_file,
                application_file=application_file,
            )

            applications = sync_applications_from_reports(
                report_dir=report_dir,
                task_file=task_file,
                review_file=review_file,
                application_file=application_file,
            )

            self.assertEqual(len(applications), 1)
            self.assertEqual(applications[0]["customer_name"], "backfill-customer")
            self.assertEqual(applications[0]["current_report_id"], report["id"])
            self.assertEqual(applications[0]["current_status"], "rejected")
            self.assertEqual(applications[0]["report_ids"], [report["id"]])

    def test_get_application_includes_workflow_summary_and_current_task(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            application_file = root / "applications.json"

            payload = _payload("workflow-customer", ["id_card", "bank_statement", "loan_purpose"])
            result = run_loan_review(payload)
            report = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(report, task_file=task_file)
            application = upsert_application_from_report(
                report,
                task=task,
                application_file=application_file,
            )

            detail = get_application(
                application["application_id"],
                application_file=application_file,
                task_file=task_file,
            )

            self.assertEqual(detail["current_task"]["id"], task["id"])
            workflow = detail["workflow_summary"]
            self.assertEqual(workflow["current_node"], "补充申请材料")
            self.assertEqual(workflow["next_owner"], "客户经理")
            self.assertEqual(workflow["task_type"], "document_request")
            self.assertEqual(workflow["task_status"], "open")
            self.assertIn("派发给客户经理", workflow["dispatch_reason"])
            self.assertEqual(workflow["blocked_at"], "补充申请材料")
            self.assertTrue(any(action["code"] == "upload_documents" for action in workflow["available_actions"]))
            self.assertTrue(any(action["code"] == "open_report" for action in workflow["available_actions"]))
            self.assertTrue(any(action["code"] == "decision_replay" for action in workflow["available_actions"]))


if __name__ == "__main__":
    unittest.main()
