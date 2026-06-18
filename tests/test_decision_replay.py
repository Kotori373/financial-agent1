import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from bank_agent.agent import run_loan_review, run_post_loan_monitor
from bank_agent.decision_replay import batch_replay_loan_reports, replay_loan_report
from bank_agent.report_store import save_report
from bank_agent.rule_config import load_rule_config
from tests.test_agent import COMPLETE_PERSONAL_DOCUMENTS, GOOD_CREDIT_SUMMARY, LOW_RISK_STATEMENT, MONITOR_STATEMENT


def _low_risk_payload(customer_name="回放客户"):
    return {
        "customer": {"name": customer_name},
        "loan_type": "personal",
        "loan": {
            "amount": 100000,
            "annual_rate_percent": 4.8,
            "term_months": 36,
            "monthly_income": 30000,
            "existing_monthly_debt": 0,
        },
        "submitted_documents": COMPLETE_PERSONAL_DOCUMENTS,
        "credit_summary": GOOD_CREDIT_SUMMARY,
        "statement_csv": LOW_RISK_STATEMENT,
    }


def _strict_credit_rules():
    config = deepcopy(load_rule_config())
    config["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 750
    return config


class DecisionReplayTests(unittest.TestCase):
    def test_replay_loan_report_compares_original_and_replayed_decision(self):
        payload = _low_risk_payload()
        original_result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir)
            record = save_report("loan_review", payload, original_result, report_dir=report_dir)

            replay = replay_loan_report(record["id"], report_dir=report_dir, rules_config=_strict_credit_rules())

            self.assertEqual(replay["report_id"], record["id"])
            self.assertEqual(replay["customer_name"], "回放客户")
            self.assertEqual(replay["original"]["risk_level"], "低风险")
            self.assertEqual(replay["original"]["application_status"], "auto_pass")
            self.assertEqual(replay["replayed"]["risk_level"], "高风险")
            self.assertEqual(replay["replayed"]["application_status"], "manual_review_required")
            self.assertEqual(replay["replayed"]["assignee_role"], "风险经理")
            self.assertTrue(replay["comparison"]["risk_level_changed"])
            self.assertTrue(replay["comparison"]["application_status_changed"])
            self.assertTrue(replay["comparison"]["assignee_role_changed"])
            self.assertIn("risk_level", replay["comparison"]["changed_fields"])
            self.assertIn("application_status", replay["comparison"]["changed_fields"])
            self.assertEqual(replay["impact_level"], "high")
            self.assertFalse(replay["saved"])

    def test_batch_replay_loan_reports_summarizes_impacted_reports(self):
        payload = _low_risk_payload("批量回放客户")
        original_result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir)
            save_report("loan_review", payload, original_result, report_dir=report_dir)

            result = batch_replay_loan_reports(report_dir=report_dir, rules_config=_strict_credit_rules())

            self.assertEqual(result["summary"]["total_reports"], 1)
            self.assertEqual(result["summary"]["impacted_reports"], 1)
            self.assertEqual(result["summary"]["high_impact_reports"], 1)
            self.assertEqual(len(result["items"]), 1)
            self.assertEqual(result["items"][0]["impact_level"], "high")

    def test_replay_rejects_non_loan_report(self):
        payload = {
            "customer": {"name": "贷后客户"},
            "as_of": "2026-06-12",
            "statement_csv": MONITOR_STATEMENT,
            "repayments": [
                {"due_date": "2026-04-10", "paid_date": "2026-04-10", "amount": 6500},
            ],
        }
        result = run_post_loan_monitor(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir)
            record = save_report("post_loan_monitor", payload, result, report_dir=report_dir)

            with self.assertRaises(ValueError) as context:
                replay_loan_report(record["id"], report_dir=report_dir)

            self.assertIn("only loan_review reports can be replayed", str(context.exception))


if __name__ == "__main__":
    unittest.main()
