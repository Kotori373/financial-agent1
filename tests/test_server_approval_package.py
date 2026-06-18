import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from urllib.request import Request, urlopen

from bank_agent.agent import run_loan_review
from bank_agent.application_store import upsert_application_from_report
from bank_agent.report_store import save_report
from bank_agent.task_store import create_agent_task_from_report
from tests.test_agent import GOOD_CREDIT_SUMMARY, LOAN_STATEMENT
from tests.test_server_session import _json_request, _running_server


@contextmanager
def _approval_package_env(root: Path):
    keys = {
        "BANK_AGENT_REPORT_DIR": root / "reports",
        "BANK_AGENT_TASK_FILE": root / "agent_tasks.json",
        "BANK_AGENT_APPLICATION_FILE": root / "applications.json",
        "BANK_AGENT_AUDIT_FILE": root / "audit_events.json",
        "BANK_AGENT_REVIEW_FILE": root / "manual_reviews.json",
        "BANK_AGENT_DOCUMENT_INDEX_FILE": root / "document_uploads.json",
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
        "customer": {"name": "server-package-customer"},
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


class ServerApprovalPackageTests(unittest.TestCase):
    def test_approval_package_can_be_loaded_and_rendered_over_http(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _approval_package_env(root) as paths:
                payload = _payload()
                result = run_loan_review(payload)
                record = save_report("loan_review", payload, result, report_dir=paths["BANK_AGENT_REPORT_DIR"])
                task = create_agent_task_from_report(record, task_file=paths["BANK_AGENT_TASK_FILE"])
                application = upsert_application_from_report(
                    record,
                    task=task,
                    application_file=paths["BANK_AGENT_APPLICATION_FILE"],
                    audit_file=paths["BANK_AGENT_AUDIT_FILE"],
                )

                with _running_server() as base_url:
                    status, package_payload = _json_request(
                        base_url,
                        "/api/approval-packages/%s" % application["application_id"],
                    )
                    html_status, html_payload = _json_request(
                        base_url,
                        "/api/approval-packages/%s/html" % application["application_id"],
                    )
                    pdf_response = urlopen(
                        Request("%s/api/approval-packages/%s/pdf" % (base_url, application["application_id"]))
                    )
                    pdf_status = pdf_response.status
                    pdf_content_type = pdf_response.headers.get("Content-Type")
                    pdf_body = pdf_response.read()

        self.assertEqual(status, 200)
        self.assertEqual(package_payload["approval_package"]["application"]["application_id"], application["application_id"])
        self.assertEqual(package_payload["approval_package"]["manifest"]["report_count"], 1)
        self.assertEqual(html_status, 200)
        self.assertTrue(html_payload["file_name"].endswith(".html"))
        self.assertIn("银行信贷审批包", html_payload["html"])
        self.assertEqual(pdf_status, 200)
        self.assertEqual(pdf_content_type, "application/pdf")
        self.assertTrue(pdf_body.startswith(b"%PDF-1.4"))
        self.assertIn(b"%%EOF", pdf_body)


if __name__ == "__main__":
    unittest.main()
