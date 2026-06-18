import tempfile
import unittest
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.application_store import upsert_application_from_report
from bank_agent.approval_package import build_approval_package, render_approval_package_html, render_approval_package_pdf
from bank_agent.audit_store import append_audit_event
from bank_agent.document_store import save_document_upload
from bank_agent.report_store import save_report
from bank_agent.review_store import save_manual_review
from bank_agent.task_store import create_agent_task_from_report, update_agent_task
from tests.test_agent import GOOD_CREDIT_SUMMARY, LOAN_STATEMENT
from tests.test_agent_tasks import _document_upload, _structured_review_opinion


def _payload(customer_name):
    return {
        "customer": {"name": customer_name, "customer_id": "CUST-APPROVAL-1"},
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


class ApprovalPackageTests(unittest.TestCase):
    def test_approval_package_collects_application_evidence_and_audit_trail(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            application_file = root / "applications.json"
            audit_file = root / "audit_events.json"
            document_dir = root / "documents"
            document_index_file = root / "document_uploads.json"
            review_file = root / "manual_reviews.json"

            payload = _payload("approval-package-customer")
            result = run_loan_review(payload)
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(record, task_file=task_file)
            application = upsert_application_from_report(
                record,
                task=task,
                application_file=application_file,
                audit_file=audit_file,
            )
            save_document_upload(
                report_id=record["id"],
                task_id=task["id"],
                document_code="income_proof",
                file_name="income_proof.pdf",
                content_type="application/pdf",
                content_base64=_document_upload("income_proof")["content_base64"],
                document_dir=document_dir,
                index_file=document_index_file,
            )
            update_agent_task(task["id"], "done", task_file=task_file)
            review = save_manual_review(
                task,
                decision="request_documents",
                reviewer="客户经理A",
                comment="需要补充收入证明",
                requested_documents=["income_proof"],
                structured_opinion=_structured_review_opinion(document_completeness="needs_supplement"),
                review_file=review_file,
            )
            append_audit_event(
                event_type="approval_package_test",
                title="审批包测试事件",
                application_id=application["application_id"],
                root_report_id=application["root_report_id"],
                report_id=record["id"],
                task_id=task["id"],
                detail="审批包归档测试",
                audit_file=audit_file,
            )

            package = build_approval_package(
                application["application_id"],
                report_dir=report_dir,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
                document_index_file=document_index_file,
                review_file=review_file,
                now="2026-06-18T12:00:00",
            )

            self.assertEqual(package["package_type"], "loan_approval_package")
            self.assertEqual(package["application"]["application_id"], application["application_id"])
            self.assertEqual(package["final_summary"]["current_report_id"], record["id"])
            self.assertEqual(package["final_summary"]["current_status"], "waiting_documents")
            self.assertEqual(package["manifest"]["report_count"], 1)
            self.assertEqual(package["manifest"]["task_count"], 1)
            self.assertEqual(package["manifest"]["document_upload_count"], 1)
            self.assertEqual(package["manifest"]["manual_review_count"], 1)
            self.assertGreaterEqual(package["manifest"]["audit_event_count"], 2)
            self.assertEqual(package["reports"][0]["id"], record["id"])
            self.assertIn("risk_traceability", package["reports"][0])
            self.assertEqual(package["tasks"][0]["id"], task["id"])
            self.assertEqual(package["document_uploads"][0]["document_code"], "income_proof")
            self.assertEqual(package["manual_reviews"][0]["id"], review["id"])
            self.assertTrue(any(event["event_type"] == "approval_package_test" for event in package["audit_events"]))
            self.assertTrue(package["timeline"])

    def test_approval_package_html_contains_printable_sections(self):
        package = {
            "id": "approval-package-1",
            "generated_at": "2026-06-18T12:00:00",
            "application": {
                "application_id": "application-1",
                "customer_name": "张三",
                "loan_amount": 100000,
                "current_status_label": "待人工复核",
            },
            "final_summary": {
                "current_risk_level": "中风险",
                "current_recommendation": "建议人工复核",
                "current_report_id": "loan-review-1",
            },
            "manifest": {
                "report_count": 1,
                "task_count": 1,
                "document_upload_count": 1,
                "manual_review_count": 1,
                "audit_event_count": 1,
            },
            "reports": [{"id": "loan-review-1", "risk_level": "中风险", "recommendation": "建议人工复核"}],
            "tasks": [{"id": "agent-task-1", "title": "人工复核", "status": "open", "assignee_role": "客户经理"}],
            "document_uploads": [{"id": "doc-1", "document_code": "income_proof", "file_name": "income.pdf"}],
            "manual_reviews": [{"id": "review-1", "decision_label": "通过", "reviewer": "客户经理A"}],
            "audit_events": [{"id": "event-1", "title": "生成报告", "created_at": "2026-06-18T12:00:00"}],
        }

        html = render_approval_package_html(package)

        self.assertIn("<!doctype html>", html)
        self.assertIn("银行信贷审批包", html)
        self.assertIn("application-1", html)
        self.assertIn("报告链", html)
        self.assertIn("人工复核记录", html)
        self.assertIn("审计日志", html)

    def test_approval_package_pdf_contains_printable_archive(self):
        package = {
            "id": "approval-package-1",
            "generated_at": "2026-06-18T12:00:00",
            "application": {
                "application_id": "application-1",
                "customer_name": "张三",
                "loan_amount": 100000,
                "current_status_label": "待人工复核",
            },
            "final_summary": {
                "current_risk_level": "中风险",
                "current_recommendation": "建议人工复核",
                "current_report_id": "loan-review-1",
            },
            "manifest": {
                "report_count": 1,
                "task_count": 1,
                "document_upload_count": 1,
                "manual_review_count": 1,
                "audit_event_count": 1,
                "timeline_event_count": 1,
            },
            "reports": [{"id": "loan-review-1", "risk_level": "中风险", "recommendation": "建议人工复核"}],
            "tasks": [{"id": "agent-task-1", "title": "人工复核", "status": "open", "assignee_role": "客户经理"}],
            "document_uploads": [{"id": "doc-1", "document_code": "income_proof", "file_name": "income.pdf"}],
            "manual_reviews": [{"id": "review-1", "decision_label": "通过", "reviewer": "客户经理A"}],
            "audit_events": [{"id": "event-1", "title": "生成报告", "created_at": "2026-06-18T12:00:00"}],
        }

        pdf = render_approval_package_pdf(package)

        self.assertTrue(pdf.startswith(b"%PDF-1.4"))
        self.assertIn(b"/Type /Catalog", pdf)
        self.assertIn(b"/BaseFont /STSong-Light", pdf)
        self.assertIn(b"%%EOF", pdf)


if __name__ == "__main__":
    unittest.main()
