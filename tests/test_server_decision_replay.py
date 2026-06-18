import json
import os
import tempfile
import unittest
from copy import deepcopy
from contextlib import contextmanager
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.report_store import save_report
from bank_agent.rule_config import load_rule_config
from tests.test_agent import COMPLETE_PERSONAL_DOCUMENTS, GOOD_CREDIT_SUMMARY, LOW_RISK_STATEMENT
from tests.test_server_session import _json_request, _running_server


def _payload():
    return {
        "customer": {"name": "HTTP回放客户"},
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


@contextmanager
def _replay_env(root: Path):
    rule_config = deepcopy(load_rule_config())
    rule_config["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 750
    rule_path = root / "rules.json"
    rule_path.write_text(json.dumps(rule_config, ensure_ascii=False, indent=2), encoding="utf-8")

    keys = {
        "BANK_AGENT_REPORT_DIR": root / "reports",
        "BANK_AGENT_RULE_CONFIG_PATH": rule_path,
    }
    previous = {key: os.environ.get(key) for key in keys}
    try:
        for key, value in keys.items():
            os.environ[key] = str(value)
        yield keys
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class ServerDecisionReplayTests(unittest.TestCase):
    def test_decision_replay_endpoint_replays_single_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            payload = _payload()
            record = save_report("loan_review", payload, run_loan_review(payload), report_dir=report_dir)

            with _replay_env(root):
                with _running_server() as base_url:
                    status, response = _json_request(
                        base_url,
                        "/api/decision-replay",
                        {"report_id": record["id"]},
                        method="POST",
                    )

            self.assertEqual(status, 200)
            replay = response["replay"]
            self.assertEqual(replay["report_id"], record["id"])
            self.assertEqual(replay["original"]["application_status"], "auto_pass")
            self.assertEqual(replay["replayed"]["application_status"], "manual_review_required")
            self.assertEqual(replay["impact_level"], "high")

    def test_decision_replay_endpoint_batches_latest_loan_reports(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            payload = _payload()
            save_report("loan_review", payload, run_loan_review(payload), report_dir=report_dir)

            with _replay_env(root):
                with _running_server() as base_url:
                    status, response = _json_request(
                        base_url,
                        "/api/decision-replay",
                        {"limit": 10},
                        method="POST",
                    )

            self.assertEqual(status, 200)
            self.assertEqual(response["summary"]["total_reports"], 1)
            self.assertEqual(response["summary"]["impacted_reports"], 1)
            self.assertEqual(response["summary"]["high_impact_reports"], 1)
            self.assertEqual(len(response["items"]), 1)


if __name__ == "__main__":
    unittest.main()
