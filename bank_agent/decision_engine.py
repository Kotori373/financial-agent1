from __future__ import annotations

from bank_agent.approval_flow import build_approval_flow, current_approval_step
from bank_agent.confidence_engine import LOW_CONFIDENCE_REVIEW_REASON
from bank_agent.risk_engine import REQUIRED_DOCUMENTS


DOCUMENT_LABELS = {
    "id_card": "身份证明",
    "income_proof": "收入证明",
    "credit_authorization": "征信授权",
    "bank_statement": "银行流水",
    "loan_purpose": "贷款用途证明",
    "business_license": "营业执照",
    "legal_person_id": "法定代表人身份证明",
    "tax_record": "纳税记录",
}


def _document_item(code: str) -> dict:
    label = DOCUMENT_LABELS.get(code, code)
    return {
        "code": code,
        "label": label,
        "message": "请补充%s" % label,
    }


def _confidence_reasons(agent_confidence: dict | None) -> list[str]:
    confidence = agent_confidence or {}
    if not confidence.get("low_confidence") and confidence.get("level") != "low":
        return []
    reasons = [LOW_CONFIDENCE_REVIEW_REASON]
    for reason in confidence.get("reasons") or []:
        if reason and reason not in reasons:
            reasons.append(reason)
    return reasons


def _review_reasons(risk_result: dict, agent_confidence: dict | None = None) -> list[str]:
    reasons = list(risk_result.get("triggered_rules") or [])
    for reason in _confidence_reasons(agent_confidence):
        if reason not in reasons:
            reasons.append(reason)
    return reasons


def _is_low_confidence(agent_confidence: dict | None) -> bool:
    confidence = agent_confidence or {}
    return bool(confidence.get("low_confidence") or confidence.get("level") == "low")


def _review_task(risk_result: dict, approval_flow: dict | None = None, agent_confidence: dict | None = None) -> dict:
    reasons = _review_reasons(risk_result, agent_confidence)
    current_step = current_approval_step(approval_flow) or {}
    return {
        "task_type": "manual_review",
        "title": current_step.get("title") or "贷款初审人工复核",
        "assignee_role": current_step.get("role_label") or "客户经理",
        "due_in_business_days": current_step.get("due_in_business_days") or 3,
        "priority": current_step.get("priority") or ("high" if risk_result.get("risk_level") == "高风险" else "normal"),
        "reasons": reasons,
        "approval_flow": approval_flow or {},
        "approval_step_id": current_step.get("id") or "",
    }


def _document_verification_review_task(
    risk_result: dict,
    document_verification: dict,
    approval_flow: dict | None = None,
    agent_confidence: dict | None = None,
) -> dict:
    reasons = _review_reasons(risk_result, agent_confidence)
    if document_verification.get("status") == "passed":
        reasons.append("材料规格核验通过")
        reasons.append("请人工核验材料真实性与业务合规性")
    current_step = current_approval_step(approval_flow) or {}
    return {
        "task_type": "manual_review",
        "title": current_step.get("title") or "材料核验后人工复核",
        "assignee_role": current_step.get("role_label") or "客户经理",
        "due_in_business_days": current_step.get("due_in_business_days") or 3,
        "priority": current_step.get("priority") or ("high" if risk_result.get("risk_level") == "高风险" else "normal"),
        "reasons": reasons,
        "approval_flow": approval_flow or {},
        "approval_step_id": current_step.get("id") or "",
    }


def build_loan_agent_decision(
    loan_type: str,
    risk_result: dict,
    document_verification: dict | None = None,
    agent_confidence: dict | None = None,
    loan_amount: float = 0,
    credit_summary: dict | None = None,
    approval_policy_config: dict | None = None,
) -> dict:
    missing = risk_result.get("missing_documents") or []
    if missing:
        requested_documents = [_document_item(code) for code in missing]
        return {
            "application_status": "waiting_documents",
            "status_label": "等待补充资料",
            "action_required": True,
            "next_action": "请补充缺失材料后重新提交贷款初审",
            "requested_documents": requested_documents,
            "follow_up_questions": [item["message"] for item in requested_documents],
            "review_task": None,
            "required_documents": REQUIRED_DOCUMENTS.get(loan_type, REQUIRED_DOCUMENTS["personal"]),
        }

    document_verification = document_verification or {}
    if document_verification.get("status") == "passed":
        approval_flow = build_approval_flow(loan_amount, risk_result, credit_summary, policy_config=approval_policy_config)
        return {
            "application_status": "manual_review_required",
            "status_label": "材料核验通过，等待人工复核",
            "action_required": True,
            "next_action": "材料规格核验通过，请客户经理人工核验材料真实性与业务合规性",
            "requested_documents": [],
            "follow_up_questions": [],
            "review_task": _document_verification_review_task(risk_result, document_verification, approval_flow, agent_confidence),
            "approval_flow": approval_flow,
            "required_documents": REQUIRED_DOCUMENTS.get(loan_type, REQUIRED_DOCUMENTS["personal"]),
        }

    if _is_low_confidence(agent_confidence):
        approval_flow = build_approval_flow(loan_amount, risk_result, credit_summary, policy_config=approval_policy_config)
        return {
            "application_status": "manual_review_required",
            "status_label": "Agent 置信度低，等待人工复核",
            "action_required": True,
            "next_action": "Agent 置信度低，需要客户经理结合流水、材料和征信人工确认",
            "requested_documents": [],
            "follow_up_questions": [],
            "review_task": _review_task(risk_result, approval_flow, agent_confidence),
            "approval_flow": approval_flow,
            "required_documents": REQUIRED_DOCUMENTS.get(loan_type, REQUIRED_DOCUMENTS["personal"]),
        }

    risk_level = risk_result.get("risk_level")
    if risk_level == "低风险":
        return {
            "application_status": "auto_pass",
            "status_label": "可进入审批流程",
            "action_required": False,
            "next_action": "资料齐全且初审风险较低，可进入后续审批流程",
            "requested_documents": [],
            "follow_up_questions": [],
            "review_task": None,
            "required_documents": REQUIRED_DOCUMENTS.get(loan_type, REQUIRED_DOCUMENTS["personal"]),
        }

    approval_flow = build_approval_flow(loan_amount, risk_result, credit_summary, policy_config=approval_policy_config)
    return {
        "application_status": "manual_review_required",
        "status_label": "需要人工复核",
        "action_required": True,
        "next_action": "请客户经理结合征信、材料真实性和行内政策进行人工复核",
        "requested_documents": [],
        "follow_up_questions": [],
        "review_task": _review_task(risk_result, approval_flow, agent_confidence),
        "approval_flow": approval_flow,
        "required_documents": REQUIRED_DOCUMENTS.get(loan_type, REQUIRED_DOCUMENTS["personal"]),
    }
