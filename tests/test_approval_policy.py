import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from bank_agent.approval_policy import load_approval_policy, save_approval_policy, validate_approval_policy
from bank_agent.approval_policy_version_store import (
    create_approval_policy_version,
    ensure_approval_policy_version_for_config,
    get_approval_policy_version,
    list_approval_policy_versions,
)


class ApprovalPolicyTests(unittest.TestCase):
    def test_save_and_load_approval_policy_roundtrip(self):
        config = deepcopy(load_approval_policy())
        config["approval_flow"]["risk_reviewer_score_min"] = 55

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "approval_policy.json"
            saved = save_approval_policy(config, path=path)
            loaded = load_approval_policy(path=path)

        self.assertEqual(saved["approval_flow"]["risk_reviewer_score_min"], 55)
        self.assertEqual(loaded["approval_flow"]["risk_reviewer_score_min"], 55)

    def test_validate_approval_policy_rejects_missing_role(self):
        config = deepcopy(load_approval_policy())
        config["approval_flow"]["roles"] = [
            role for role in config["approval_flow"]["roles"] if role["role"] != "customer_manager"
        ]

        with self.assertRaises(ValueError) as context:
            validate_approval_policy(config)

        self.assertIn("customer_manager", str(context.exception))

    def test_validate_approval_policy_rejects_duplicate_role_label(self):
        config = deepcopy(load_approval_policy())
        for role in config["approval_flow"]["roles"]:
            if role["role"] == "branch_manager":
                role["label"] = "客户经理"

        with self.assertRaises(ValueError) as context:
            validate_approval_policy(config)

        self.assertIn("label is duplicated", str(context.exception))

    def test_create_and_reuse_approval_policy_version(self):
        config = deepcopy(load_approval_policy())

        with tempfile.TemporaryDirectory() as temp_dir:
            version_file = Path(temp_dir) / "approval_policy_versions.json"
            first = ensure_approval_policy_version_for_config(
                config,
                operator="system",
                summary="baseline",
                version_file=version_file,
                created_at="2026-06-16T10:00:00",
            )
            duplicate = ensure_approval_policy_version_for_config(
                config,
                operator="system",
                summary="baseline",
                version_file=version_file,
                created_at="2026-06-16T10:05:00",
            )
            changed = deepcopy(config)
            changed["approval_flow"]["branch_manager_loan_amount_min"] = 300000
            second = create_approval_policy_version(
                changed,
                operator="risk-admin",
                summary="lower branch threshold",
                previous_config=config,
                version_file=version_file,
                created_at="2026-06-16T10:10:00",
            )

            self.assertEqual(first["id"], duplicate["id"])
            self.assertEqual(second["id"], "approval-policy-version-000002")
            self.assertEqual(second["change_summary"][0]["path"], "approval_flow.branch_manager_loan_amount_min")
            self.assertEqual(len(list_approval_policy_versions(version_file=version_file)), 2)
            self.assertEqual(get_approval_policy_version(second["id"], version_file=version_file)["operator"], "risk-admin")


if __name__ == "__main__":
    unittest.main()
