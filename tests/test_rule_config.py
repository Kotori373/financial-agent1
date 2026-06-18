import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from bank_agent.rule_config import load_rule_config, save_rule_config, validate_rule_config


class RuleConfigTests(unittest.TestCase):
    def test_save_and_load_rule_config_roundtrip(self):
        config = deepcopy(load_rule_config())
        config["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 650

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "rules.json"
            saved = save_rule_config(config, path=path)
            loaded = load_rule_config(path=path)

        self.assertEqual(saved["loan_review"]["rules"]["credit_score"]["high_risk_below"], 650)
        self.assertEqual(loaded["loan_review"]["rules"]["credit_score"]["high_risk_below"], 650)

    def test_validate_rule_config_rejects_invalid_threshold_order(self):
        config = deepcopy(load_rule_config())
        config["loan_review"]["rules"]["debt_to_income"]["medium_min"] = 0.7
        config["loan_review"]["rules"]["debt_to_income"]["high_above"] = 0.6

        with self.assertRaises(ValueError) as context:
            validate_rule_config(config)

        self.assertIn("debt_to_income", str(context.exception))

    def test_validate_rule_config_rejects_negative_score(self):
        config = deepcopy(load_rule_config())
        config["loan_review"]["rules"]["credit_score"]["high_score"] = -1

        with self.assertRaises(ValueError) as context:
            validate_rule_config(config)

        self.assertIn("high_score", str(context.exception))


if __name__ == "__main__":
    unittest.main()
