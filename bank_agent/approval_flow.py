from __future__ import annotations

from copy import deepcopy
from typing import Optional

from bank_agent.approval_policy import load_approval_policy, role_by_code, validate_approval_policy


ROLE_LABELS = {
    "customer_manager": "客户经理",
    "risk_reviewer": "风险经理",
    "branch_manager": "分行主管",
    "compliance_reviewer": "合规复核",
}


def _risk_score(risk_result: dict) -> int:
    try:
        return int(risk_result.get("risk_score") or 0)
    except (TypeError, ValueError):
        return 0


def _role_config(policy_config: dict, role: str) -> dict:
    try:
        return role_by_code(policy_config, role)
    except ValueError:
        return {
            "role": role,
            "label": ROLE_LABELS.get(role, role),
            "title": "%s review" % role,
            "reason": "",
            "due_in_business_days": 2,
            "priority": "normal",
        }


def _step(role: str, order: int, role_config: dict, reason: str = "", priority: str = "") -> dict:
    return {
        "id": "%s_review" % role,
        "order": order,
        "role": role,
        "role_label": role_config.get("label") or ROLE_LABELS.get(role, role),
        "title": role_config.get("title") or ("%s review" % role),
        "reason": reason or role_config.get("reason") or "",
        "status": "pending",
        "due_in_business_days": role_config.get("due_in_business_days") or 2,
        "priority": priority or role_config.get("priority") or "normal",
        "reviewer": "",
        "decision": "",
        "comment": "",
        "reviewed_at": "",
    }


def _append_step(steps: list[dict], policy_config: dict, role: str, reason: str = "", priority: str = "") -> None:
    if any(step.get("role") == role for step in steps):
        return
    steps.append(_step(role, len(steps) + 1, _role_config(policy_config, role), reason=reason, priority=priority))


def build_approval_flow(
    loan_amount: float,
    risk_result: dict,
    credit_summary: Optional[dict] = None,
    policy_config: Optional[dict] = None,
) -> dict:
    risk_result = risk_result or {}
    credit_summary = credit_summary or {}
    policy_config = validate_approval_policy(policy_config) if policy_config else load_approval_policy()
    policy = policy_config["approval_flow"]
    score = _risk_score(risk_result)
    risk_level = risk_result.get("risk_level") or ""
    loan_amount = float(loan_amount or 0)
    reasons = list(risk_result.get("triggered_rules") or [])
    risk_score_min = int(policy["risk_reviewer_score_min"])
    branch_amount_min = float(policy["branch_manager_loan_amount_min"])
    compliance_score_min = int(policy["compliance_score_min"])
    requires_risk_reviewer = risk_level == "高风险" or score >= risk_score_min

    steps: list[dict] = []
    if requires_risk_reviewer:
        _append_step(steps, policy_config, "risk_reviewer", priority="high")
    else:
        _append_step(steps, policy_config, "customer_manager", priority="normal")
    if loan_amount >= branch_amount_min:
        _append_step(steps, policy_config, "branch_manager", priority="high")
    if (policy["require_compliance_on_enforcement_record"] and credit_summary.get("has_enforcement_record")) or score >= compliance_score_min:
        _append_step(steps, policy_config, "compliance_reviewer", priority="high")

    return {
        "status": "pending" if steps else "not_required",
        "current_step_id": steps[0]["id"] if steps else "",
        "policy_snapshot": deepcopy(policy_config),
        "risk_score": score,
        "risk_level": risk_level,
        "loan_amount": loan_amount,
        "reasons": reasons,
        "steps": steps,
    }


def current_approval_step(flow: Optional[dict]) -> Optional[dict]:
    if not flow:
        return None
    current_id = flow.get("current_step_id") or ""
    for step in flow.get("steps") or []:
        if step.get("id") == current_id:
            return step
    return next_pending_step(flow)


def next_pending_step(flow: Optional[dict]) -> Optional[dict]:
    if not flow:
        return None
    pending = [step for step in flow.get("steps") or [] if step.get("status") == "pending"]
    if not pending:
        return None
    return sorted(pending, key=lambda item: int(item.get("order") or 0))[0]


def mark_step_decision(
    flow: dict,
    step_id: str,
    decision: str,
    reviewer: str,
    comment: str,
    reviewed_at: str,
) -> dict:
    updated = deepcopy(flow or {})
    steps = updated.get("steps") or []
    target = None
    for step in steps:
        if step.get("id") == step_id:
            target = step
            break
    if not target:
        raise ValueError("approval step not found")
    if target.get("status") != "pending":
        raise ValueError("approval step is not pending")

    target["status"] = decision
    target["decision"] = decision
    target["reviewer"] = reviewer or ""
    target["comment"] = comment or ""
    target["reviewed_at"] = reviewed_at or ""

    if decision == "approved":
        next_step = next_pending_step(updated)
        if next_step:
            updated["status"] = "pending"
            updated["current_step_id"] = next_step.get("id") or ""
        else:
            updated["status"] = "approved"
            updated["current_step_id"] = ""
        return updated

    if decision == "request_documents":
        updated["status"] = "waiting_documents"
        updated["current_step_id"] = ""
        return updated

    updated["status"] = "rejected"
    updated["current_step_id"] = ""
    return updated
