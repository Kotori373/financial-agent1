from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APPROVAL_POLICY_PATH = ROOT / "config" / "approval_policy.json"
REQUIRED_ROLES = {"customer_manager", "risk_reviewer", "branch_manager", "compliance_reviewer"}


def get_approval_policy_path(path: Optional[Path] = None) -> Path:
    if path:
        return Path(path)
    configured = os.environ.get("BANK_AGENT_APPROVAL_POLICY_PATH")
    return Path(configured) if configured else DEFAULT_APPROVAL_POLICY_PATH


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


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError("%s must be a boolean" % field)
    return value


def _validate_role(item: dict, index: int) -> None:
    if not isinstance(item, dict):
        raise ValueError("approval_flow.roles.%s must be an object" % index)
    role = item.get("role")
    if not isinstance(role, str) or not role.strip():
        raise ValueError("approval_flow.roles.%s.role is required" % index)
    for key in ("label", "title", "reason"):
        if not isinstance(item.get(key), str) or not item.get(key).strip():
            raise ValueError("approval_flow.roles.%s.%s is required" % (index, key))
    _require_integer(item.get("due_in_business_days"), "approval_flow.roles.%s.due_in_business_days" % index)
    if item.get("priority") not in ("normal", "high"):
        raise ValueError("approval_flow.roles.%s.priority must be normal or high" % index)


def validate_approval_policy(config: dict) -> dict:
    if not isinstance(config, dict):
        raise ValueError("approval policy must be an object")
    approval_flow = config.get("approval_flow")
    if not isinstance(approval_flow, dict):
        raise ValueError("approval policy missing approval_flow")

    _require_integer(approval_flow.get("risk_reviewer_score_min"), "approval_flow.risk_reviewer_score_min")
    _require_number(approval_flow.get("branch_manager_loan_amount_min"), "approval_flow.branch_manager_loan_amount_min")
    _require_integer(approval_flow.get("compliance_score_min"), "approval_flow.compliance_score_min")
    _require_bool(
        approval_flow.get("require_compliance_on_enforcement_record"),
        "approval_flow.require_compliance_on_enforcement_record",
    )

    roles = approval_flow.get("roles")
    if not isinstance(roles, list) or not roles:
        raise ValueError("approval_flow.roles must contain roles")
    seen_roles = set()
    seen_labels = set()
    for index, item in enumerate(roles):
        _validate_role(item, index)
        role = item["role"]
        if role in seen_roles:
            raise ValueError("approval_flow.roles.%s.role is duplicated" % index)
        seen_roles.add(role)
        label = item["label"].strip()
        if label in seen_labels:
            raise ValueError("approval_flow.roles.%s.label is duplicated" % index)
        seen_labels.add(label)

    missing_roles = sorted(REQUIRED_ROLES - seen_roles)
    if missing_roles:
        raise ValueError("approval_flow.roles missing %s" % ", ".join(missing_roles))
    return config


def load_approval_policy(path: Optional[Path] = None) -> dict:
    target = get_approval_policy_path(path)
    config = json.loads(target.read_text(encoding="utf-8"))
    return validate_approval_policy(config)


def save_approval_policy(config: dict, path: Optional[Path] = None) -> dict:
    validated = validate_approval_policy(config)
    target = get_approval_policy_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target.with_suffix(target.suffix + ".tmp")
    temp_path.write_text(json.dumps(validated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp_path.replace(target)
    return validated


def role_by_code(config: dict, role_code: str) -> dict:
    approval_flow = validate_approval_policy(config)["approval_flow"]
    for role in approval_flow["roles"]:
        if role.get("role") == role_code:
            return role
    raise ValueError("approval role not found")
