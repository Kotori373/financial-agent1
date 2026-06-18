from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Optional

from bank_agent.agent import run_loan_review
from bank_agent.approval_policy import load_approval_policy
from bank_agent.report_store import get_report, list_reports
from bank_agent.rule_config import load_rule_config


def _review_task(decision: dict) -> dict:
    return decision.get("review_task") or {}


def _assignee_role(decision: dict) -> str:
    review_task = _review_task(decision)
    if review_task.get("assignee_role"):
        return review_task["assignee_role"]
    flow = decision.get("approval_flow") or review_task.get("approval_flow") or {}
    current_id = flow.get("current_step_id") or ""
    for step in flow.get("steps") or []:
        if step.get("id") == current_id:
            return step.get("role_label") or ""
    return ""


def _approval_step_id(decision: dict) -> str:
    review_task = _review_task(decision)
    if review_task.get("approval_step_id"):
        return review_task["approval_step_id"]
    flow = decision.get("approval_flow") or review_task.get("approval_flow") or {}
    return flow.get("current_step_id") or ""


def _risk_score(result: dict) -> int:
    try:
        return int(((result.get("risk_result") or {}).get("risk_score")) or 0)
    except (TypeError, ValueError):
        return 0


def _confidence_score(result: dict) -> int:
    try:
        return int((result.get("agent_confidence") or {}).get("score") or 0)
    except (TypeError, ValueError):
        return 0


def _summary_from_result(result: dict) -> dict:
    risk = result.get("risk_result") or {}
    decision = result.get("agent_decision") or {}
    confidence = result.get("agent_confidence") or {}
    review_task = _review_task(decision)
    return {
        "risk_level": risk.get("risk_level") or "",
        "risk_score": risk.get("risk_score") if risk.get("risk_score") is not None else 0,
        "recommendation": risk.get("recommendation") or "",
        "application_status": decision.get("application_status") or "",
        "status_label": decision.get("status_label") or "",
        "next_action": decision.get("next_action") or "",
        "assignee_role": _assignee_role(decision),
        "approval_step_id": _approval_step_id(decision),
        "confidence_level": confidence.get("level") or "",
        "confidence_score": confidence.get("score") if confidence.get("score") is not None else 0,
        "triggered_rules": list(risk.get("triggered_rules") or []),
        "review_reasons": list(review_task.get("reasons") or []),
    }


def _changed_fields(original: dict, replayed: dict) -> list[str]:
    fields = [
        "risk_level",
        "risk_score",
        "recommendation",
        "application_status",
        "assignee_role",
        "approval_step_id",
        "confidence_level",
        "confidence_score",
    ]
    return [field for field in fields if original.get(field) != replayed.get(field)]


def _comparison(original: dict, replayed: dict) -> dict:
    changed_fields = _changed_fields(original, replayed)
    original_rules = set(original.get("triggered_rules") or [])
    replayed_rules = set(replayed.get("triggered_rules") or [])
    return {
        "changed": bool(changed_fields),
        "changed_fields": changed_fields,
        "risk_level_changed": "risk_level" in changed_fields,
        "risk_score_changed": "risk_score" in changed_fields,
        "risk_score_delta": int(replayed.get("risk_score") or 0) - int(original.get("risk_score") or 0),
        "application_status_changed": "application_status" in changed_fields,
        "assignee_role_changed": "assignee_role" in changed_fields,
        "confidence_changed": "confidence_level" in changed_fields or "confidence_score" in changed_fields,
        "confidence_score_delta": int(replayed.get("confidence_score") or 0) - int(original.get("confidence_score") or 0),
        "added_triggered_rules": sorted(replayed_rules - original_rules),
        "removed_triggered_rules": sorted(original_rules - replayed_rules),
    }


def _impact_level(comparison: dict) -> str:
    if comparison.get("application_status_changed") or comparison.get("assignee_role_changed"):
        return "high"
    if comparison.get("risk_level_changed") or comparison.get("risk_score_changed") or comparison.get("confidence_changed"):
        return "medium"
    return "none"


def _replay_result(
    payload: dict,
    rules_config: Optional[dict],
    approval_policy_config: Optional[dict],
) -> dict:
    return run_loan_review(
        deepcopy(payload),
        use_ollama=False,
        rules_config=rules_config or load_rule_config(),
        approval_policy_config=approval_policy_config or load_approval_policy(),
    )


def replay_loan_report(
    report_id: str,
    report_dir: Optional[Path] = None,
    rules_config: Optional[dict] = None,
    approval_policy_config: Optional[dict] = None,
) -> dict:
    record = get_report(report_id, report_dir=report_dir)
    if record.get("type") != "loan_review":
        raise ValueError("only loan_review reports can be replayed")

    payload = record.get("input") or {}
    original_result = record.get("result") or {}
    replayed_result = _replay_result(payload, rules_config, approval_policy_config)
    original = _summary_from_result(original_result)
    replayed = _summary_from_result(replayed_result)
    comparison = _comparison(original, replayed)

    return {
        "report_id": record.get("id") or report_id,
        "report_type": record.get("type") or "",
        "created_at": record.get("created_at") or "",
        "customer_name": record.get("customer_name") or ((original_result.get("customer") or {}).get("name") or ""),
        "original_rule_version": record.get("rule_version") or {},
        "original_approval_policy_version": record.get("approval_policy_version") or {},
        "original": original,
        "replayed": replayed,
        "comparison": comparison,
        "impact_level": _impact_level(comparison),
        "saved": False,
    }


def batch_replay_loan_reports(
    report_ids: Optional[list[str]] = None,
    limit: int = 20,
    report_dir: Optional[Path] = None,
    rules_config: Optional[dict] = None,
    approval_policy_config: Optional[dict] = None,
) -> dict:
    if limit <= 0:
        raise ValueError("limit must be greater than 0")

    if report_ids:
        selected_ids = report_ids[:limit]
    else:
        selected_ids = [item["id"] for item in list_reports(report_type="loan_review", report_dir=report_dir)[:limit]]

    items = [
        replay_loan_report(
            report_id,
            report_dir=report_dir,
            rules_config=rules_config,
            approval_policy_config=approval_policy_config,
        )
        for report_id in selected_ids
    ]
    impacted = [item for item in items if item["comparison"].get("changed")]
    high_impact = [item for item in items if item.get("impact_level") == "high"]
    medium_impact = [item for item in items if item.get("impact_level") == "medium"]

    return {
        "summary": {
            "total_reports": len(items),
            "impacted_reports": len(impacted),
            "high_impact_reports": len(high_impact),
            "medium_impact_reports": len(medium_impact),
            "no_impact_reports": len(items) - len(impacted),
        },
        "items": items,
        "saved": False,
    }
