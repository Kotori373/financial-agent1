from __future__ import annotations

import json
from typing import Optional

from bank_agent.ollama_client import OllamaClient, OllamaError


SYSTEM_PROMPT = (
    "你是银行信贷辅助分析助手。只根据输入数据生成报告。"
    "不得承诺放款，不得替代人工审批。"
    "风险等级、处理建议、触发规则必须完全引用规则引擎结果，不得自行修改。"
)


def _json_block(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _locked_header(data: dict) -> str:
    locked = data.get("locked_conclusion") or {}
    risk = data.get("risk_result") or {}
    triggered = locked.get("triggered_rules") or []
    lines = [
        "规则引擎锁定结论",
        "风险等级：%s" % (locked.get("risk_level") or "未评定"),
        "风险总分：%s" % (risk.get("risk_score") if risk.get("risk_score") is not None else "未计算"),
        "处理建议：%s" % (locked.get("recommendation") or "未生成"),
        "触发规则：%s" % ("；".join(triggered) if triggered else "未触发明显风险规则"),
        "",
    ]
    return "\n".join(lines)


def _format_rule_evaluations(data: dict) -> str:
    rules = (data.get("risk_result") or {}).get("rule_evaluations") or []
    if not rules:
        return "无规则明细"

    lines = []
    for item in rules:
        lines.append(
            "- %s：当前值 %s；阈值 %s；结果 %s"
            % (
                item.get("name") or item.get("code"),
                item.get("current_value"),
                item.get("threshold"),
                "%s；分值 %s" % (item.get("status"), item.get("score") or 0),
            )
        )
    return "\n".join(lines)


def _format_score_details(data: dict) -> str:
    details = (data.get("risk_result") or {}).get("score_details") or []
    if not details:
        return "未触发扣分项"
    return "\n".join(
        "- %s：%s 分，%s" % (item.get("name") or item.get("code"), item.get("score") or 0, item.get("message") or item.get("status"))
        for item in details
    )


def _format_agent_confidence(data: dict) -> str:
    confidence = data.get("agent_confidence") or {}
    if not confidence:
        return "决策置信度：未计算"

    reasons = confidence.get("reasons") or []
    factors = confidence.get("factors") or []
    lines = [
        "决策置信度：%s（%s 分）。"
        % (
            confidence.get("level_label") or confidence.get("level") or "未评定",
            confidence.get("score") if confidence.get("score") is not None else "未计算",
        )
    ]
    if reasons:
        lines.append("置信度原因：%s。" % "；".join(reasons))
    if factors:
        lines.append("置信度因素：")
        lines.extend(
            "- %s：%s；%s"
            % (
                item.get("label") or item.get("code"),
                item.get("status") or "-",
                item.get("evidence") or "-",
            )
            for item in factors
        )
    return "\n".join(lines)


def _format_agent_decision(data: dict) -> str:
    decision = data.get("agent_decision") or {}
    requested = decision.get("requested_documents") or []
    review_task = decision.get("review_task")
    lines = [
        "申请状态：%s（%s）" % (decision.get("status_label") or "未评定", decision.get("application_status") or "-"),
        "下一步动作：%s" % (decision.get("next_action") or "-"),
    ]
    if requested:
        lines.append("需补充材料：%s。" % "、".join(item.get("label") or item.get("code") for item in requested))
    if review_task:
        lines.append(
            "人工复核待办：%s；处理人：%s；期限：%s 个工作日；优先级：%s。"
            % (
                review_task.get("title") or "-",
                review_task.get("assignee_role") or "-",
                review_task.get("due_in_business_days") or "-",
                review_task.get("priority") or "-",
            )
        )
    return "\n".join(lines)


def _format_audit_trail(data: dict) -> str:
    audit_trail = data.get("audit_trail") or []
    if not audit_trail:
        return "暂无执行轨迹"
    return "\n".join(
        "- %s：%s（%s）" % (
            item.get("title") or item.get("step") or "未命名步骤",
            item.get("detail") or "-",
            item.get("status") or "-",
        )
        for item in audit_trail
    )


def _format_document_verification(data: dict) -> str:
    verification = data.get("document_verification") or {}
    items = verification.get("items") or []
    if not items:
        return "暂无上传材料核验记录"
    return "\n".join(
        "- %s（%s）：%s"
        % (
            item.get("label") or item.get("document_code") or "-",
            item.get("file_name") or "-",
            item.get("summary") or item.get("status") or "-",
        )
        for item in items
    )


def _loan_template(data: dict) -> str:
    customer = data.get("customer", {})
    loan = data.get("loan_metrics", {})
    risk = data.get("risk_result", {})
    statement = data.get("statement_summary", {})
    credit = data.get("credit_summary", {})
    income_check = risk.get("income_check") or {}
    missing = risk.get("missing_documents") or []

    return "\n".join(
        [
            _locked_header(data),
            "贷款初审报告",
            "",
            "一、客户与申请概况",
            "客户名称：%s" % (customer.get("name") or "未填写"),
            "贷款金额：%.2f 元，期限：%s 个月，年利率：%.4g%%"
            % (
                float(loan.get("loan_amount") or 0),
                loan.get("term_months") or 0,
                float(loan.get("annual_rate_percent") or 0),
            ),
            "",
            "二、还款能力",
            "预计月供：%.2f 元；月供收入比：%.2f%%；负债收入比：%.2f%%。"
            % (
                float(loan.get("monthly_payment") or 0),
                float(loan.get("payment_to_income_ratio") or 0) * 100,
                float(loan.get("debt_to_income_ratio") or 0) * 100,
            ),
            "申报月收入：%.2f 元；流水月均收入：%.2f 元；收入差异比例：%.2f%%。"
            % (
                float(income_check.get("declared_monthly_income") or 0),
                float(income_check.get("statement_avg_monthly_income") or 0),
                float(income_check.get("income_gap_ratio") or 0) * 100,
            ),
            "流水解析：%s 笔交易，%s 个月，月均收入 %.2f 元，月均支出 %.2f 元，月均结余 %.2f 元。"
            % (
                statement.get("transactions_count") or 0,
                statement.get("months_count") or 0,
                float(statement.get("avg_monthly_income") or 0),
                float(statement.get("avg_monthly_expense") or 0),
                float(statement.get("avg_monthly_balance") or 0),
            ),
            "",
            "三、征信摘要",
            "征信评分：%.0f 分；近 24 个月逾期：%s 次；当前贷款笔数：%s 笔。"
            % (
                float(credit.get("score") or 0),
                credit.get("overdue_count_24m") or 0,
                credit.get("active_loan_count") or 0,
            ),
            "信用卡使用率：%.2f%%；近 3 个月查询次数：%s 次；司法执行记录：%s。"
            % (
                float(credit.get("credit_card_utilization") or 0) * 100,
                credit.get("inquiry_count_3m") or 0,
                "有" if credit.get("has_enforcement_record") else "无",
            ),
            "",
            "四、评分明细",
            "风险总分：%s。" % (risk.get("risk_score") if risk.get("risk_score") is not None else "未计算"),
            _format_score_details(data),
            "",
            "五、Agent 决策置信度",
            _format_agent_confidence(data),
            "",
            "六、Agent 处理状态",
            _format_agent_decision(data),
            "",
            "七、Agent 执行轨迹",
            _format_audit_trail(data),
            "",
            "八、规则解释",
            _format_rule_evaluations(data),
            "",
            "九、材料情况",
            "缺失材料：%s。" % ("、".join(missing) if missing else "无"),
            "上传材料核验：",
            _format_document_verification(data),
            "",
            "十、人工复核意见",
            "本报告仅作为贷前辅助分析，不构成最终授信决策。建议由客户经理结合征信、真实材料和行内政策继续复核。",
        ]
    )


def _post_loan_template(data: dict) -> str:
    customer = data.get("customer", {})
    repayment = data.get("repayment_summary", {})
    statement = data.get("statement_summary", {})

    return "\n".join(
        [
            _locked_header(data),
            "贷后风险监控报告",
            "",
            "一、客户概况",
            "客户名称：%s" % (customer.get("name") or "未填写"),
            "",
            "二、还款与流水变化",
            "最大逾期天数：%s 天；逾期次数：%s 次。"
            % (repayment.get("max_overdue_days") or 0, repayment.get("overdue_count") or 0),
            "流水解析：%s 笔交易，%s 个月，月均收入 %.2f 元，月均支出 %.2f 元，月均结余 %.2f 元。"
            % (
                statement.get("transactions_count") or 0,
                statement.get("months_count") or 0,
                float(statement.get("avg_monthly_income") or 0),
                float(statement.get("avg_monthly_expense") or 0),
                float(statement.get("avg_monthly_balance") or 0),
            ),
            "近两个月收入下降比例：%.2f%%；借贷/还款类交易：%s 笔。"
            % (
                float(statement.get("income_decline_ratio") or 0) * 100,
                statement.get("lending_related_count") or 0,
            ),
            "",
            "三、规则解释",
            _format_rule_evaluations(data),
            "",
            "四、跟进建议",
            "本报告仅作为贷后辅助监控依据。建议客户经理结合还款账户、征信变化和客户回访结果确认后续措施。",
        ]
    )


def generate_report(report_type: str, data: dict, ollama_client: Optional[OllamaClient] = None) -> dict:
    template = _loan_template(data) if report_type == "loan_review" else _post_loan_template(data)
    locked_header = _locked_header(data)
    if not ollama_client:
        return {
            "report": template,
            "report_source": "template",
            "llm_error": None,
        }

    prompt = (
        "请根据以下结构化分析结果生成简洁、专业的银行业务报告。\n"
        "必须保留并逐字引用 locked_conclusion 中的 risk_level、recommendation、triggered_rules。\n"
        "不要编造未提供的信息。\n\n"
        + _json_block(data)
    )
    try:
        report = ollama_client.chat(prompt, system_prompt=SYSTEM_PROMPT).strip()
        if not report.startswith("规则引擎锁定结论"):
            report = locked_header + report
        return {
            "report": report,
            "report_source": "ollama",
            "llm_error": None,
        }
    except OllamaError as exc:
        return {
            "report": template,
            "report_source": "template",
            "llm_error": str(exc),
        }
