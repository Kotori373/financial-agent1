import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

from bank_agent.rule_config import load_rule_config, save_rule_config
from tests.test_server_session import _json_request, _running_server


@contextmanager
def _rule_change_env(root: Path):
    keys = {
        "BANK_AGENT_RULE_CONFIG_PATH": root / "rules.json",
        "BANK_AGENT_RULE_VERSION_FILE": root / "rule_versions.json",
        "BANK_AGENT_RULE_CHANGE_REQUEST_FILE": root / "rule_change_requests.json",
        "BANK_AGENT_AUDIT_FILE": root / "audit_events.json",
        "BANK_AGENT_SESSION_FILE": root / "sessions.json",
    }
    previous = {key: os.environ.get(key) for key in keys}
    try:
        save_rule_config(load_rule_config(), path=keys["BANK_AGENT_RULE_CONFIG_PATH"])
        for key, value in keys.items():
            os.environ[key] = str(value)
        yield keys
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class ServerRuleChangeRequestTests(unittest.TestCase):
    def test_direct_rule_config_publish_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _rule_change_env(root) as paths:
                config = load_rule_config(paths["BANK_AGENT_RULE_CONFIG_PATH"])
                proposed = deepcopy(config)
                proposed["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 650

                with _running_server() as base_url:
                    status, payload = _json_request(
                        base_url,
                        "/api/rules-config",
                        {"config": proposed},
                        method="PUT",
                    )

                self.assertEqual(status, 409)
                self.assertIn("rule change request", payload["error"])
                saved = json.loads(paths["BANK_AGENT_RULE_CONFIG_PATH"].read_text(encoding="utf-8"))
                self.assertEqual(
                    saved["loan_review"]["rules"]["credit_score"]["high_risk_below"],
                    config["loan_review"]["rules"]["credit_score"]["high_risk_below"],
                )

    def test_rule_change_request_requires_session_and_risk_approval(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _rule_change_env(root) as paths:
                config = load_rule_config(paths["BANK_AGENT_RULE_CONFIG_PATH"])
                proposed = deepcopy(config)
                proposed["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 650

                with _running_server() as base_url:
                    no_token_status, no_token_payload = _json_request(
                        base_url,
                        "/api/rule-change-requests",
                        {"config": proposed, "summary": "提高征信准入阈值"},
                        method="POST",
                    )
                    _, customer_login = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "customer-manager-a"},
                        method="POST",
                    )
                    create_status, create_payload = _json_request(
                        base_url,
                        "/api/rule-change-requests",
                        {"config": proposed, "summary": "提高征信准入阈值", "impact": "更多客户转人工"},
                        method="POST",
                        token=customer_login["session_token"],
                    )
                    request_id = create_payload["rule_change_request"]["id"]
                    customer_approve_status, customer_approve_payload = _json_request(
                        base_url,
                        "/api/rule-change-requests/%s/approve" % request_id,
                        {"comment": "客户经理尝试审批"},
                        method="POST",
                        token=customer_login["session_token"],
                    )
                    _, risk_login = _json_request(
                        base_url,
                        "/api/session/login",
                        {"user_id": "risk-manager-a"},
                        method="POST",
                    )
                    approve_status, approve_payload = _json_request(
                        base_url,
                        "/api/rule-change-requests/%s/approve" % request_id,
                        {"comment": "同意发布"},
                        method="POST",
                        token=risk_login["session_token"],
                    )
                    list_status, list_payload = _json_request(base_url, "/api/rule-change-requests?status=approved")

                self.assertEqual(no_token_status, 401)
                self.assertIn("session token", no_token_payload["error"])
                self.assertEqual(create_status, 200)
                self.assertEqual(create_payload["rule_change_request"]["status"], "pending")
                self.assertEqual(customer_approve_status, 401)
                self.assertIn("risk reviewer", customer_approve_payload["error"])
                self.assertEqual(approve_status, 200)
                self.assertEqual(approve_payload["rule_change_request"]["status"], "approved")
                self.assertEqual(approve_payload["rule_change_request"]["rule_version"]["id"], "rule-version-000001")
                self.assertEqual(list_status, 200)
                self.assertEqual(list_payload["rule_change_requests"][0]["id"], request_id)
                saved = json.loads(paths["BANK_AGENT_RULE_CONFIG_PATH"].read_text(encoding="utf-8"))
                self.assertEqual(saved["loan_review"]["rules"]["credit_score"]["high_risk_below"], 650)


if __name__ == "__main__":
    unittest.main()
