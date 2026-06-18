import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from bank_agent.rule_config import load_rule_config
from bank_agent.rule_version_store import (
    create_rule_version,
    ensure_rule_version_for_config,
    get_rule_version,
    list_rule_versions,
    summarize_rule_version,
)


class RuleVersionStoreTests(unittest.TestCase):
    def test_create_list_and_get_rule_version(self):
        config = deepcopy(load_rule_config())

        with tempfile.TemporaryDirectory() as temp_dir:
            version_file = Path(temp_dir) / "rule_versions.json"
            first = create_rule_version(
                config,
                operator="risk-admin",
                summary="initial policy",
                version_file=version_file,
                created_at="2026-06-16T10:00:00",
            )
            changed = deepcopy(config)
            changed["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 650
            second = create_rule_version(
                changed,
                operator="risk-admin",
                summary="tighten credit score",
                version_file=version_file,
                created_at="2026-06-16T10:05:00",
            )

            self.assertEqual(first["id"], "rule-version-000001")
            self.assertEqual(second["id"], "rule-version-000002")
            self.assertEqual(second["version_number"], 2)
            self.assertEqual(second["operator"], "risk-admin")
            self.assertEqual(second["config_snapshot"]["loan_review"]["rules"]["credit_score"]["high_risk_below"], 650)
            self.assertEqual(second["change_summary"][0]["path"], "loan_review.rules.credit_score.high_risk_below")
            self.assertEqual(second["change_summary"][0]["before"], 600)
            self.assertEqual(second["change_summary"][0]["after"], 650)

            versions = list_rule_versions(version_file=version_file)
            self.assertEqual([item["id"] for item in versions], ["rule-version-000002", "rule-version-000001"])
            self.assertNotIn("config_snapshot", versions[0])
            self.assertEqual(get_rule_version("rule-version-000002", version_file=version_file)["summary"], "tighten credit score")

    def test_ensure_rule_version_reuses_latest_matching_snapshot(self):
        config = deepcopy(load_rule_config())

        with tempfile.TemporaryDirectory() as temp_dir:
            version_file = Path(temp_dir) / "rule_versions.json"
            first = ensure_rule_version_for_config(
                config,
                operator="system",
                summary="baseline",
                version_file=version_file,
                created_at="2026-06-16T10:00:00",
            )
            second = ensure_rule_version_for_config(
                config,
                operator="system",
                summary="baseline",
                version_file=version_file,
                created_at="2026-06-16T10:05:00",
            )

            self.assertEqual(first["id"], second["id"])
            self.assertEqual(len(list_rule_versions(version_file=version_file)), 1)

            changed = deepcopy(config)
            changed["loan_review"]["score_cap"] = 90
            third = ensure_rule_version_for_config(
                changed,
                operator="system",
                summary="manual sync",
                version_file=version_file,
                created_at="2026-06-16T10:10:00",
            )

            self.assertEqual(third["id"], "rule-version-000002")
            self.assertEqual(len(list_rule_versions(version_file=version_file)), 2)

    def test_summarize_rule_version_omits_config_snapshot(self):
        config = deepcopy(load_rule_config())

        with tempfile.TemporaryDirectory() as temp_dir:
            version = create_rule_version(config, version_file=Path(temp_dir) / "rule_versions.json")
            summary = summarize_rule_version(version)

            self.assertEqual(summary["id"], version["id"])
            self.assertEqual(summary["version_number"], 1)
            self.assertNotIn("config_snapshot", summary)


if __name__ == "__main__":
    unittest.main()
