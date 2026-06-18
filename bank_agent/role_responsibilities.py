from __future__ import annotations

from typing import Optional

from bank_agent.approval_flow import ROLE_LABELS
from bank_agent.approval_policy import load_approval_policy, validate_approval_policy
from bank_agent.confidence_engine import LOW_CONFIDENCE_REVIEW_REASON
from bank_agent.decision_engine import DOCUMENT_LABELS
from bank_agent.permission_matrix import task_required_role


def _policy(policy_config: Optional[dict] = None) -> dict:
    return validate_approval_policy(policy_config) if policy_config else load_approval_policy()


def _role_config(policy_config: dict, role: str) -> dict:
    for item in policy_config["approval_flow"].get("roles") or []:
        if item.get("role") == role:
            return item
    return {"role": role, "label": ROLE_LABELS.get(role, role), "title": role, "reason": ""}


def build_role_responsibilities(policy_config: Optional[dict] = None) -> list[dict]:
    policy_config = _policy(policy_config)
    policy = policy_config["approval_flow"]
    role_templates = {
        "customer_manager": {
            "duties": ["核对客户基础材料、征信摘要和规则命中情况", "处理补充申请材料", "核验补充材料真实性与业务合规性"],
            "dispatch_triggers": [
                "申请缺少必需材料时生成补材料待办",
                "材料规格核验通过后进入客户经理人工核验",
                "未达到风险经理阈值时进入客户经理首审节点",
            ],
        },
        "risk_reviewer": {
            "duties": ["复核高风险贷款申请", "判断风险规则命中是否可接受", "给出通过、拒绝或退回补材料意见"],
            "dispatch_triggers": [
                "风险等级为高风险时进入风险经理复核",
                "风险总分达到 %s 分时进入风险经理复核" % policy["risk_reviewer_score_min"],
            ],
        },
        "branch_manager": {
            "duties": ["审批大额贷款申请", "复核风险经理通过后的分行权限事项"],
            "dispatch_triggers": [
                "贷款金额达到 %s 元时进入分行主管审批" % policy["branch_manager_loan_amount_min"],
            ],
        },
        "compliance_reviewer": {
            "duties": ["复核司法执行、合规关注和极高风险事项", "判断申请是否满足合规准入要求"],
            "dispatch_triggers": [
                "存在司法执行记录时进入合规复核" if policy["require_compliance_on_enforcement_record"] else "司法执行记录不强制进入合规复核",
                "风险总分达到 %s 分时进入合规复核" % policy["compliance_score_min"],
            ],
        },
    }

    rows = []
    for role in ("customer_manager", "risk_reviewer", "branch_manager", "compliance_reviewer"):
        role_config = _role_config(policy_config, role)
        template = role_templates[role]
        rows.append(
            {
                "role": role,
                "label": role_config.get("label") or ROLE_LABELS.get(role, role),
                "title": role_config.get("title") or "",
                "policy_reason": role_config.get("reason") or "",
                "duties": template["duties"],
                "dispatch_triggers": template["dispatch_triggers"],
            }
        )
    return rows


def _document_label(item) -> str:
    if isinstance(item, dict):
        code = item.get("code") or ""
        return item.get("label") or DOCUMENT_LABELS.get(code, code)
    return DOCUMENT_LABELS.get(str(item or ""), str(item or ""))


def _format_amount(value) -> str:
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        return "0"
    if amount.is_integer():
        return str(int(amount))
    return "%.2f" % amount


def _approval_step_reason(task: dict) -> str:
    step_id = task.get("approval_step_id") or ""
    flow = task.get("approval_flow") or {}
    for step in flow.get("steps") or []:
        if step.get("id") == step_id:
            return step.get("reason") or ""
    return ""


def explain_task_dispatch(task: dict, policy_config: Optional[dict] = None) -> dict:
    task = task or {}
    policy_config = _policy(policy_config)
    policy = policy_config["approval_flow"]
    role = task_required_role(task)
    label = ROLE_LABELS.get(role) or task.get("assignee_role") or role or "-"
    flow = task.get("approval_flow") or {}
    risk_score = flow.get("risk_score")
    loan_amount = flow.get("loan_amount")
    step_reason = _approval_step_reason(task)
    review_reasons = list(task.get("review_reasons") or [])
    low_confidence = any(LOW_CONFIDENCE_REVIEW_REASON in str(item) for item in review_reasons)

    if task.get("task_type") == "document_request":
        documents = [_document_label(item) for item in task.get("requested_documents") or []]
        summary = "缺少或退回补充材料：%s，派发给%s处理补材料" % ("、".join(filter(None, documents)) or "-", label)
        return {
            "role": role,
            "role_label": label,
            "summary": summary,
            "basis": ["待办类型为补充申请材料", "客户经理负责材料收集和客户沟通"],
        }

    if role == "risk_reviewer":
        summary = "风险总分 %s，达到风险经理复核阈值 %s，派发给%s人工复核" % (
            risk_score if risk_score is not None else "-",
            policy["risk_reviewer_score_min"],
            label,
        )
    elif role == "branch_manager":
        summary = "贷款金额 %s 元，达到分行主管审批阈值 %s 元，派发给%s审批" % (
            _format_amount(loan_amount),
            _format_amount(policy["branch_manager_loan_amount_min"]),
            label,
        )
    elif role == "compliance_reviewer":
        summary = "存在合规关注或风险总分达到 %s，派发给%s复核" % (
            policy["compliance_score_min"],
            label,
        )
    elif role == "customer_manager" and low_confidence:
        summary = "%s，派发给%s人工复核" % (LOW_CONFIDENCE_REVIEW_REASON, label)
    elif role == "customer_manager":
        summary = "当前审批节点为客户经理首审或材料核验，派发给%s处理" % label
    else:
        summary = "根据当前审批节点派发给%s处理" % label

    basis = [item for item in [step_reason, *review_reasons] if item]
    return {
        "role": role,
        "role_label": label,
        "summary": summary,
        "basis": basis,
    }
