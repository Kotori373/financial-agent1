import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from bank_agent.audit_store import list_audit_events
from bank_agent.rule_change_request_store import (
    approve_rule_change_request,
    create_rule_change_request,
    list_rule_change_requests,
    reject_rule_change_request,
)
from bank_agent.rule_config import load_rule_config, save_rule_config
from bank_agent.rule_version_store import list_rule_versions


class RuleChangeRequestStoreTests(unittest.TestCase):
    def test_create_request_does_not_publish_until_approved(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            rule_config_path = root / "rules.json"
            request_file = root / "rule_change_requests.json"
            version_file = root / "rule_versions.json"
            audit_file = root / "audit_events.json"
            current = load_rule_config()
            save_rule_config(current, path=rule_config_path)
            proposed = deepcopy(current)
            proposed["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 650

            request = create_rule_change_request(
                proposed,
                requester="客户经理A",
                requester_role="customer_manager",
                summary="提高征信准入阈值",
                impact="预计更多客户进入人工复核",
                current_config=current,
                request_file=request_file,
                audit_file=audit_file,
            )

            self.assertEqual(request["id"], "rule-change-request-000001")
            self.assertEqual(request["status"], "pending")
            self.assertEqual(request["requester"], "客户经理A")
            self.assertEqual(request["changed_count"], 1)
            self.assertEqual(load_rule_config(rule_config_path)["loan_review"]["rules"]["credit_score"]["high_risk_below"], current["loan_review"]["rules"]["credit_score"]["high_risk_below"])
            self.assertEqual(list_rule_versions(version_file=version_file), [])
            self.assertEqual(list_rule_change_requests(request_file=request_file)[0]["id"], request["id"])
            self.assertEqual(list_audit_events(event_type="rule_change_requested", audit_file=audit_file)[0]["actor"], "客户经理A")

    def test_approve_request_publishes_rule_config_and_version(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            rule_config_path = root / "rules.json"
            request_file = root / "rule_change_requests.json"
            version_file = root / "rule_versions.json"
            audit_file = root / "audit_events.json"
            current = load_rule_config()
            save_rule_config(current, path=rule_config_path)
            proposed = deepcopy(current)
            proposed["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 650
            request = create_rule_change_request(
                proposed,
                requester="客户经理A",
                requester_role="customer_manager",
                summary="提高征信准入阈值",
                current_config=current,
                request_file=request_file,
                audit_file=audit_file,
            )

            approved = approve_rule_change_request(
                request["id"],
                approver="风险经理A",
                approver_role="risk_reviewer",
                comment="同意发布",
                request_file=request_file,
                rule_config_path=rule_config_path,
                version_file=version_file,
                audit_file=audit_file,
            )

            self.assertEqual(approved["status"], "approved")
            self.assertEqual(approved["approver"], "风险经理A")
            self.assertEqual(approved["rule_version"]["id"], "rule-version-000001")
            self.assertEqual(load_rule_config(rule_config_path)["loan_review"]["rules"]["credit_score"]["high_risk_below"], 650)
            self.assertEqual(list_rule_versions(version_file=version_file)[0]["id"], "rule-version-000001")
            events = list_audit_events(event_type="rule_change_approved", audit_file=audit_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["metadata"]["rule_change_request_id"], request["id"])
            with self.assertRaises(ValueError):
                approve_rule_change_request(
                    request["id"],
                    approver="风险经理A",
                    approver_role="risk_reviewer",
                    request_file=request_file,
                    rule_config_path=rule_config_path,
                    version_file=version_file,
                )

    def test_reject_request_does_not_publish(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            rule_config_path = root / "rules.json"
            request_file = root / "rule_change_requests.json"
            audit_file = root / "audit_events.json"
            current = load_rule_config()
            save_rule_config(current, path=rule_config_path)
            proposed = deepcopy(current)
            proposed["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 650
            request = create_rule_change_request(
                proposed,
                requester="客户经理A",
                requester_role="customer_manager",
                summary="提高征信准入阈值",
                current_config=current,
                request_file=request_file,
                audit_file=audit_file,
            )

            rejected = reject_rule_change_request(
                request["id"],
                reviewer="风险经理A",
                reviewer_role="risk_reviewer",
                comment="影响说明不足",
                request_file=request_file,
                audit_file=audit_file,
            )

            self.assertEqual(rejected["status"], "rejected")
            self.assertEqual(load_rule_config(rule_config_path)["loan_review"]["rules"]["credit_score"]["high_risk_below"], current["loan_review"]["rules"]["credit_score"]["high_risk_below"])
            self.assertEqual(list_audit_events(event_type="rule_change_rejected", audit_file=audit_file)[0]["actor"], "风险经理A")


if __name__ == "__main__":
    unittest.main()
