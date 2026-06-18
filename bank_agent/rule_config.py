from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULE_CONFIG_PATH = ROOT / "config" / "rules.json"


def get_rule_config_path(path: Optional[Path] = None) -> Path:
    if path:
        return Path(path)
    configured = os.environ.get("BANK_AGENT_RULE_CONFIG_PATH")
    return Path(configured) if configured else DEFAULT_RULE_CONFIG_PATH


def _require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("%s must be a number" % field)
    if value < 0:
        raise ValueError("%s cannot be negative" % field)
    return float(value)


def _require_integer(value, field: str) -> int:
    number = _require_number(value, field)
    if int(number) != number:
        raise ValueError("%s must be an integer" % field)
    return int(number)


def _validate_rule_numbers(rules: dict) -> None:
    for rule_code, rule in rules.items():
        if not isinstance(rule, dict):
            raise ValueError("loan_review.rules.%s must be an object" % rule_code)
        for key, value in rule.items():
            field = "loan_review.rules.%s.%s" % (rule_code, key)
            if key.endswith("_score"):
                _require_integer(value, field)
            else:
                _require_number(value, field)


def _validate_threshold_order(rules: dict, rule_code: str, lower_key: str, upper_key: str) -> None:
    rule = rules.get(rule_code) or {}
    if lower_key not in rule or upper_key not in rule:
        return
    lower = float(rule[lower_key])
    upper = float(rule[upper_key])
    if upper <= lower:
        raise ValueError("loan_review.rules.%s.%s must be greater than %s" % (rule_code, upper_key, lower_key))


def validate_rule_config(config: dict) -> dict:
    if not isinstance(config, dict):
        raise ValueError("rules config must be an object")
    loan_review = config.get("loan_review")
    if not isinstance(loan_review, dict) or "rules" not in loan_review:
        raise ValueError("rules config missing loan_review.rules")
    rules = loan_review["rules"]
    if not isinstance(rules, dict):
        raise ValueError("loan_review.rules must be an object")

    _require_integer(loan_review.get("score_cap"), "loan_review.score_cap")
    _validate_rule_numbers(rules)
    _validate_threshold_order(rules, "payment_to_income", "medium_min", "high_above")
    _validate_threshold_order(rules, "debt_to_income", "medium_min", "high_above")
    _validate_threshold_order(rules, "income_consistency", "medium_above", "high_above")
    return config


def load_rule_config(path: Optional[Path] = None) -> dict:
    target = get_rule_config_path(path)
    config = json.loads(target.read_text(encoding="utf-8"))
    return validate_rule_config(config)


def save_rule_config(config: dict, path: Optional[Path] = None) -> dict:
    validated = validate_rule_config(config)
    target = get_rule_config_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target.with_suffix(target.suffix + ".tmp")
    temp_path.write_text(json.dumps(validated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_path.replace(target)
    return validated
