import tempfile
import unittest
from pathlib import Path

from bank_agent.report_store import get_report, list_reports, save_report


class ReportStoreTests(unittest.TestCase):
    def test_save_list_and_get_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            record = save_report(
                report_type="loan_review",
                request_payload={"customer": {"name": "Zhang San"}},
                result={
                    "customer": {"name": "Zhang San"},
                    "risk_result": {
                        "risk_level": "中风险",
                        "recommendation": "建议人工复核",
                    },
                },
                report_dir=Path(temp_dir),
            )

            self.assertTrue(record["id"].startswith("loan-review-"))
            self.assertEqual(record["customer_name"], "Zhang San")
            self.assertEqual(record["risk_level"], "中风险")

            records = list_reports(report_dir=Path(temp_dir))
            self.assertEqual(len(records), 1)
            self.assertNotIn("result", records[0])

            detail = get_report(record["id"], report_dir=Path(temp_dir))
            self.assertEqual(detail["id"], record["id"])
            self.assertEqual(detail["result"]["risk_result"]["risk_level"], "中风险")

    def test_save_report_records_rule_version(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            record = save_report(
                report_type="loan_review",
                request_payload={"customer": {"name": "Zhang San"}},
                result={
                    "customer": {"name": "Zhang San"},
                    "risk_result": {
                        "risk_level": "low",
                        "recommendation": "approve",
                    },
                    "rule_version": {
                        "id": "rule-version-000123",
                        "version_number": 123,
                        "created_at": "2026-06-16T10:00:00",
                        "summary": "policy update",
                    },
                    "approval_policy_version": {
                        "id": "approval-policy-version-000007",
                        "version_number": 7,
                        "created_at": "2026-06-16T10:01:00",
                        "summary": "approval policy update",
                    },
                },
                report_dir=Path(temp_dir),
            )

            self.assertEqual(record["rule_version_id"], "rule-version-000123")
            self.assertEqual(record["rule_version_number"], 123)
            self.assertEqual(record["approval_policy_version_id"], "approval-policy-version-000007")
            self.assertEqual(record["approval_policy_version_number"], 7)

            records = list_reports(report_dir=Path(temp_dir))
            self.assertEqual(records[0]["rule_version_id"], "rule-version-000123")
            self.assertEqual(records[0]["approval_policy_version_id"], "approval-policy-version-000007")

            detail = get_report(record["id"], report_dir=Path(temp_dir))
            self.assertEqual(detail["rule_version"]["id"], "rule-version-000123")
            self.assertEqual(detail["approval_policy_version"]["id"], "approval-policy-version-000007")

    def test_list_reports_filters_type_and_risk_level(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir)
            save_report(
                report_type="loan_review",
                request_payload={},
                result={
                    "customer": {"name": "A"},
                    "risk_result": {"risk_level": "低风险", "recommendation": "建议进入审批流程"},
                },
                report_dir=report_dir,
            )
            save_report(
                report_type="post_loan_monitor",
                request_payload={},
                result={
                    "customer": {"name": "B"},
                    "risk_result": {"risk_level": "预警", "recommendation": "客户经理应跟进"},
                },
                report_dir=report_dir,
            )

            self.assertEqual(len(list_reports(report_type="loan_review", report_dir=report_dir)), 1)
            self.assertEqual(len(list_reports(risk_level="预警", report_dir=report_dir)), 1)

    def test_get_report_rejects_unsafe_id(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(ValueError):
                get_report("../secret", report_dir=Path(temp_dir))


if __name__ == "__main__":
    unittest.main()
