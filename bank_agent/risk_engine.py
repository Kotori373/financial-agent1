from __future__ import annotations

from typing import Iterable, List, Set

from bank_agent.rule_config import load_rule_config


REQUIRED_DOCUMENTS = {
    "personal": ["id_card", "income_proof", "credit_authorization", "bank_statement", "loan_purpose"],
    "business": [
        "business_license",
        "legal_person_id",
        "tax_record",
        "bank_statement",
        "credit_authorization",
        "loan_purpose",
    ],
}


TRACE_FIELD_SOURCES = {
    "declared_income": [
        {"field": "loan.monthly_income", "label": "申报月收入", "source": "form", "source_label": "表单"},
    ],
    "payment_to_income": [
        {"field": "loan_metrics.payment_to_income_ratio", "label": "月供收入比", "source": "calculation", "source_label": "系统测算"},
        {"field": "loan.monthly_income", "label": "申报月收入", "source": "form", "source_label": "表单"},
        {"field": "loan_metrics.monthly_payment", "label": "预计月供", "source": "calculation", "source_label": "系统测算"},
    ],
    "debt_to_income": [
        {"field": "loan_metrics.debt_to_income_ratio", "label": "负债收入比", "source": "calculation", "source_label": "系统测算"},
        {"field": "loan.monthly_income", "label": "申报月收入", "source": "form", "source_label": "表单"},
    ],
    "income_consistency": [
        {"field": "loan.monthly_income", "label": "申报月收入", "source": "form", "source_label": "表单"},
        {"field": "statement.avg_monthly_income", "label": "流水月均收入", "source": "csv", "source_label": "CSV流水"},
        {"field": "risk.income_gap_ratio", "label": "收入差异比例", "source": "calculation", "source_label": "系统测算"},
    ],
    "balance_coverage": [
        {"field": "statement.avg_monthly_balance", "label": "流水月均结余", "source": "csv", "source_label": "CSV流水"},
        {"field": "loan_metrics.monthly_payment", "label": "预计月供", "source": "calculation", "source_label": "系统测算"},
    ],
    "income_volatility": [
        {"field": "statement.recent_income_volatility", "label": "近 3 个月收入波动", "source": "csv", "source_label": "CSV流水"},
    ],
    "abnormal_transactions": [
        {"field": "statement.abnormal_transactions_count", "label": "大额异常交易笔数", "source": "csv", "source_label": "CSV流水"},
    ],
    "credit_score": [
        {"field": "credit_summary.score", "label": "征信评分", "source": "credit", "source_label": "征信"},
    ],
    "credit_overdue_24m": [
        {"field": "credit_summary.overdue_count_24m", "label": "近 24 个月逾期次数", "source": "credit", "source_label": "征信"},
    ],
    "active_loan_count": [
        {"field": "credit_summary.active_loan_count", "label": "当前贷款笔数", "source": "credit", "source_label": "征信"},
    ],
    "credit_card_utilization": [
        {"field": "credit_summary.credit_card_utilization", "label": "信用卡使用率", "source": "credit", "source_label": "征信"},
    ],
    "credit_inquiry_3m": [
        {"field": "credit_summary.inquiry_count_3m", "label": "近 3 个月征信查询次数", "source": "credit", "source_label": "征信"},
    ],
    "enforcement_record": [
        {"field": "credit_summary.has_enforcement_record", "label": "司法执行记录", "source": "credit", "source_label": "征信"},
    ],
    "missing_documents": [
        {"field": "submitted_documents", "label": "已提交材料", "source": "upload", "source_label": "上传材料"},
    ],
}


def _missing_documents(loan_type: str, submitted_documents: Iterable[str]) -> List[str]:
    required = REQUIRED_DOCUMENTS.get(loan_type, REQUIRED_DOCUMENTS["personal"])
    submitted: Set[str] = set(submitted_documents or [])
    return [name for name in required if name not in submitted]


def _income_gap_ratio(declared_income: float, statement_income: float) -> float:
    if declared_income <= 0 or statement_income <= 0:
        return 0
    if declared_income <= statement_income:
        return 0
    return round((declared_income - statement_income) / statement_income, 4)


def _percent(value: float) -> str:
    return "%.2f%%" % (float(value or 0) * 100)


def _money(value: float) -> str:
    return "%.2f 元" % float(value or 0)


def _rule(
    evaluations: List[dict],
    code: str,
    name: str,
    threshold: str,
    current_value: str,
    status: str,
    message: str = "",
    score: int = 0,
) -> None:
    evaluations.append(
        {
            "code": code,
            "name": name,
            "threshold": threshold,
            "current_value": current_value,
            "status": status,
            "message": message,
            "score": score,
        }
    )


def _triggered_score(rule: dict, score_key: str) -> int:
    return int(rule.get(score_key) or 0)


def _score_details(evaluations: List[dict]) -> List[dict]:
    return [
        {
            "code": item["code"],
            "name": item["name"],
            "status": item["status"],
            "score": item["score"],
            "message": item.get("message") or "",
        }
        for item in evaluations
        if int(item.get("score") or 0) > 0
    ]


def _trace_value(value):
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, list):
        return [str(item) for item in value]
    return value


def _risk_traceability(evaluations: List[dict], loan_rules: dict, field_values: dict) -> List[dict]:
    traceability = []
    for item in evaluations:
        code = item["code"]
        field_sources = []
        for source in TRACE_FIELD_SOURCES.get(code, []):
            field_source = dict(source)
            field_source["value"] = _trace_value(field_values.get(source["field"]))
            field_sources.append(field_source)
        score = int(item.get("score") or 0)
        traceability.append(
            {
                "rule_code": code,
                "rule_name": item.get("name") or code,
                "threshold": item.get("threshold") or "",
                "current_value": item.get("current_value") or "",
                "status": item.get("status") or "",
                "score": score,
                "triggered": bool(score > 0 or item.get("message")),
                "trigger_reason": item.get("message") or "未触发",
                "field_sources": field_sources,
                "rule_snapshot": dict(loan_rules.get(code) or {}),
            }
        )
    return traceability


def evaluate_loan_review(
    loan_type: str,
    loan_metrics: dict,
    statement_summary: dict,
    submitted_documents: Iterable[str],
    credit_summary: dict,
    rules_config: dict | None = None,
) -> dict:
    triggered_rules: List[str] = []
    rule_evaluations: List[dict] = []
    high_risk = False
    medium_risk = False
    rules_config = rules_config or load_rule_config()
    loan_rules = rules_config["loan_review"]["rules"]
    score_cap = int(rules_config["loan_review"].get("score_cap") or 100)

    submitted_document_list = list(submitted_documents or [])
    missing_documents = _missing_documents(loan_type, submitted_document_list)
    declared_income = float(loan_metrics.get("monthly_income") or 0)
    payment_ratio = float(loan_metrics.get("payment_to_income_ratio") or 0)
    debt_ratio = float(loan_metrics.get("debt_to_income_ratio") or 0)
    monthly_payment_value = float(loan_metrics.get("monthly_payment") or 0)
    statement_income = float(statement_summary.get("avg_monthly_income") or 0)
    avg_balance = float(statement_summary.get("avg_monthly_balance") or 0)
    income_volatility = float(statement_summary.get("recent_income_volatility") or 0)
    abnormal_count = int(statement_summary.get("abnormal_transactions_count") or 0)
    income_gap = _income_gap_ratio(declared_income, statement_income)
    credit_score = float(credit_summary.get("score") or 0)
    overdue_count_24m = int(credit_summary.get("overdue_count_24m") or 0)
    active_loan_count = int(credit_summary.get("active_loan_count") or 0)
    card_utilization = float(credit_summary.get("credit_card_utilization") or 0)
    inquiry_count_3m = int(credit_summary.get("inquiry_count_3m") or 0)
    has_enforcement_record = bool(credit_summary.get("has_enforcement_record"))

    declared_income_rule = loan_rules["declared_income"]
    if declared_income <= 0:
        high_risk = True
        message = "申报月收入缺失或为 0"
        triggered_rules.append(message)
        _rule(
            rule_evaluations,
            "declared_income",
            "申报月收入",
            "> 0 元",
            _money(declared_income),
            "高风险",
            message,
            _triggered_score(declared_income_rule, "high_score"),
        )
    else:
        _rule(rule_evaluations, "declared_income", "申报月收入", "> 0 元", _money(declared_income), "通过")

    payment_rule = loan_rules["payment_to_income"]
    payment_medium_min = float(payment_rule["medium_min"])
    payment_high_above = float(payment_rule["high_above"])
    if payment_ratio > payment_high_above:
        high_risk = True
        message = "月供收入比超过 %.0f%%" % (payment_high_above * 100)
        triggered_rules.append(message)
        status = "高风险"
        score = _triggered_score(payment_rule, "high_score")
    elif payment_ratio >= payment_medium_min:
        medium_risk = True
        message = "月供收入比处于 %.0f%%-%.0f%%" % (payment_medium_min * 100, payment_high_above * 100)
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(payment_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "payment_to_income",
        "月供收入比",
        "< %.0f%% 通过；%.0f%%-%.0f%% 中风险；> %.0f%% 高风险"
        % (payment_medium_min * 100, payment_medium_min * 100, payment_high_above * 100, payment_high_above * 100),
        _percent(payment_ratio),
        status,
        message,
        score,
    )

    debt_rule = loan_rules["debt_to_income"]
    debt_medium_min = float(debt_rule["medium_min"])
    debt_high_above = float(debt_rule["high_above"])
    if debt_ratio > debt_high_above:
        high_risk = True
        message = "负债收入比超过 %.0f%%" % (debt_high_above * 100)
        triggered_rules.append(message)
        status = "高风险"
        score = _triggered_score(debt_rule, "high_score")
    elif debt_ratio >= debt_medium_min:
        medium_risk = True
        message = "负债收入比处于 %.0f%%-%.0f%%" % (debt_medium_min * 100, debt_high_above * 100)
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(debt_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "debt_to_income",
        "负债收入比",
        "< %.0f%% 通过；%.0f%%-%.0f%% 中风险；> %.0f%% 高风险"
        % (debt_medium_min * 100, debt_medium_min * 100, debt_high_above * 100, debt_high_above * 100),
        _percent(debt_ratio),
        status,
        message,
        score,
    )

    income_consistency_rule = loan_rules["income_consistency"]
    income_gap_medium_above = float(income_consistency_rule["medium_above"])
    income_gap_high_above = float(income_consistency_rule["high_above"])
    if statement_income <= 0:
        medium_risk = True
        message = "流水未识别到收入记录"
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(income_consistency_rule, "medium_score")
    elif income_gap > income_gap_high_above:
        high_risk = True
        message = "申报月收入明显高于流水月均收入，差异超过 %.0f%%" % (income_gap_high_above * 100)
        triggered_rules.append(message)
        status = "高风险"
        score = _triggered_score(income_consistency_rule, "high_score")
    elif income_gap > income_gap_medium_above:
        medium_risk = True
        message = "申报月收入高于流水月均收入 %.0f%%以上" % (income_gap_medium_above * 100)
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(income_consistency_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "income_consistency",
        "申报收入与流水收入一致性",
        "申报收入不应高于流水月均收入 %.0f%%以上" % (income_gap_medium_above * 100),
        _percent(income_gap),
        status,
        message,
        score,
    )

    balance_rule = loan_rules["balance_coverage"]
    if avg_balance < monthly_payment_value:
        high_risk = True
        message = "月均结余不足以覆盖本次月供"
        triggered_rules.append(message)
        status = "高风险"
        score = _triggered_score(balance_rule, "high_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "balance_coverage",
        "月均结余覆盖月供",
        "月均结余 >= 本次月供",
        "%s / 月供 %s" % (_money(avg_balance), _money(monthly_payment_value)),
        status,
        message,
        score,
    )

    volatility_rule = loan_rules["income_volatility"]
    volatility_medium_above = float(volatility_rule["medium_above"])
    if income_volatility > volatility_medium_above:
        medium_risk = True
        message = "近 3 个月收入波动超过 %.0f%%" % (volatility_medium_above * 100)
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(volatility_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "income_volatility",
        "近 3 个月收入波动",
        "<= %.0f%% 通过；> %.0f%% 中风险" % (volatility_medium_above * 100, volatility_medium_above * 100),
        _percent(income_volatility),
        status,
        message,
        score,
    )

    abnormal_rule = loan_rules["abnormal_transactions"]
    abnormal_medium_min = int(abnormal_rule["medium_min"])
    if abnormal_count >= abnormal_medium_min:
        medium_risk = True
        message = "存在多笔大额异常交易"
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(abnormal_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "abnormal_transactions",
        "大额异常交易",
        "< %s 笔通过；>= %s 笔中风险" % (abnormal_medium_min, abnormal_medium_min),
        "%s 笔" % abnormal_count,
        status,
        message,
        score,
    )

    credit_score_rule = loan_rules["credit_score"]
    credit_score_high_below = float(credit_score_rule["high_risk_below"])
    if credit_score < credit_score_high_below:
        high_risk = True
        message = "征信评分低于 %.0f" % credit_score_high_below
        triggered_rules.append(message)
        status = "高风险"
        score = _triggered_score(credit_score_rule, "high_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "credit_score",
        "征信评分",
        ">= %.0f 通过；< %.0f 高风险" % (credit_score_high_below, credit_score_high_below),
        "%.0f 分" % credit_score,
        status,
        message,
        score,
    )

    overdue_rule = loan_rules["credit_overdue_24m"]
    overdue_high_min = int(overdue_rule["high_risk_min"])
    if overdue_count_24m >= overdue_high_min:
        high_risk = True
        message = "近 24 个月逾期次数达到 %s 次及以上" % overdue_high_min
        triggered_rules.append(message)
        status = "高风险"
        score = _triggered_score(overdue_rule, "high_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "credit_overdue_24m",
        "近 24 个月逾期次数",
        "< %s 次通过；>= %s 次高风险" % (overdue_high_min, overdue_high_min),
        "%s 次" % overdue_count_24m,
        status,
        message,
        score,
    )

    active_loan_rule = loan_rules["active_loan_count"]
    active_loan_medium_min = int(active_loan_rule["medium_min"])
    if active_loan_count >= active_loan_medium_min:
        medium_risk = True
        message = "当前贷款笔数较多"
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(active_loan_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "active_loan_count",
        "当前贷款笔数",
        "< %s 笔通过；>= %s 笔中风险" % (active_loan_medium_min, active_loan_medium_min),
        "%s 笔" % active_loan_count,
        status,
        message,
        score,
    )

    card_rule = loan_rules["credit_card_utilization"]
    card_medium_above = float(card_rule["medium_above"])
    if card_utilization > card_medium_above:
        medium_risk = True
        message = "信用卡使用率超过 %.0f%%" % (card_medium_above * 100)
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(card_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "credit_card_utilization",
        "信用卡使用率",
        "<= %.0f%% 通过；> %.0f%% 中风险" % (card_medium_above * 100, card_medium_above * 100),
        _percent(card_utilization),
        status,
        message,
        score,
    )

    inquiry_rule = loan_rules["credit_inquiry_3m"]
    inquiry_medium_min = int(inquiry_rule["medium_min"])
    if inquiry_count_3m >= inquiry_medium_min:
        medium_risk = True
        message = "近 3 个月征信查询次数达到 %s 次及以上" % inquiry_medium_min
        triggered_rules.append(message)
        status = "中风险"
        score = _triggered_score(inquiry_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        score = 0
    _rule(
        rule_evaluations,
        "credit_inquiry_3m",
        "近 3 个月征信查询次数",
        "< %s 次通过；>= %s 次中风险" % (inquiry_medium_min, inquiry_medium_min),
        "%s 次" % inquiry_count_3m,
        status,
        message,
        score,
    )

    enforcement_rule = loan_rules["enforcement_record"]
    if has_enforcement_record:
        high_risk = True
        message = "存在司法执行记录"
        triggered_rules.append(message)
        status = "高风险"
        current_value = "是"
        score = _triggered_score(enforcement_rule, "high_score")
    else:
        message = ""
        status = "通过"
        current_value = "否"
        score = 0
    _rule(rule_evaluations, "enforcement_record", "司法执行记录", "无司法执行记录", current_value, status, message, score)

    missing_documents_rule = loan_rules["missing_documents"]
    if missing_documents:
        medium_risk = True
        message = "申请材料不完整"
        triggered_rules.append(message)
        status = "中风险"
        current_value = "缺少 " + "、".join(missing_documents)
        score = _triggered_score(missing_documents_rule, "medium_score")
    else:
        message = ""
        status = "通过"
        current_value = "齐全"
        score = 0
    _rule(
        rule_evaluations,
        "missing_documents",
        "申请材料完整性",
        "必需材料齐全",
        current_value,
        status,
        message,
        score,
    )

    if high_risk:
        risk_level = "高风险"
        recommendation = "暂缓，需人工复核"
    elif medium_risk:
        risk_level = "中风险"
        recommendation = "建议人工复核"
    else:
        risk_level = "低风险"
        recommendation = "建议进入审批流程"

    score_details = _score_details(rule_evaluations)
    risk_score = min(sum(item["score"] for item in score_details), score_cap)
    field_values = {
        "loan.monthly_income": declared_income,
        "loan_metrics.monthly_payment": monthly_payment_value,
        "loan_metrics.payment_to_income_ratio": payment_ratio,
        "loan_metrics.debt_to_income_ratio": debt_ratio,
        "statement.avg_monthly_income": statement_income,
        "statement.avg_monthly_balance": avg_balance,
        "statement.recent_income_volatility": income_volatility,
        "statement.abnormal_transactions_count": abnormal_count,
        "risk.income_gap_ratio": income_gap,
        "credit_summary.score": credit_score,
        "credit_summary.overdue_count_24m": overdue_count_24m,
        "credit_summary.active_loan_count": active_loan_count,
        "credit_summary.credit_card_utilization": card_utilization,
        "credit_summary.inquiry_count_3m": inquiry_count_3m,
        "credit_summary.has_enforcement_record": has_enforcement_record,
        "submitted_documents": submitted_document_list,
    }

    return {
        "risk_level": risk_level,
        "recommendation": recommendation,
        "risk_score": risk_score,
        "score_details": score_details,
        "triggered_rules": triggered_rules,
        "missing_documents": missing_documents,
        "income_check": {
            "declared_monthly_income": round(declared_income, 2),
            "statement_avg_monthly_income": round(statement_income, 2),
            "income_gap_ratio": income_gap,
        },
        "rule_evaluations": rule_evaluations,
        "risk_traceability": _risk_traceability(rule_evaluations, loan_rules, field_values),
    }


def evaluate_post_loan(repayment_summary: dict, statement_summary: dict) -> dict:
    triggered_rules: List[str] = []
    rule_evaluations: List[dict] = []
    risk_score = 0

    max_overdue_days = int(repayment_summary.get("max_overdue_days") or 0)
    overdue_count = int(repayment_summary.get("overdue_count") or 0)
    income_decline_ratio = float(statement_summary.get("income_decline_ratio") or 0)
    avg_balance = float(statement_summary.get("avg_monthly_balance") or 0)
    lending_related_count = int(statement_summary.get("lending_related_count") or 0)

    if max_overdue_days > 30:
        risk_score = max(risk_score, 3)
        message = "逾期超过 30 天"
        triggered_rules.append(message)
        status = "高危"
    elif max_overdue_days > 0 or overdue_count > 0:
        risk_score = max(risk_score, 2)
        message = "出现还款逾期"
        triggered_rules.append(message)
        status = "预警"
    else:
        message = ""
        status = "通过"
    _rule(rule_evaluations, "overdue", "还款逾期", "0 天通过；1-30 天预警；> 30 天高危", "%s 天 / %s 次" % (max_overdue_days, overdue_count), status, message)

    if income_decline_ratio > 0.3:
        risk_score = max(risk_score, 2)
        message = "近两个月收入下降超过 30%"
        triggered_rules.append(message)
        status = "预警"
    else:
        message = ""
        status = "通过"
    _rule(rule_evaluations, "income_decline", "近两个月收入下降", "<= 30% 通过；> 30% 预警", _percent(income_decline_ratio), status, message)

    if lending_related_count >= 3:
        risk_score = max(risk_score, 2)
        message = "频繁出现借贷或还款类交易"
        triggered_rules.append(message)
        status = "预警"
    elif lending_related_count > 0:
        risk_score = max(risk_score, 1)
        message = "出现借贷或还款类交易"
        triggered_rules.append(message)
        status = "关注"
    else:
        message = ""
        status = "通过"
    _rule(rule_evaluations, "lending_transactions", "借贷/还款类交易", "0 笔通过；1-2 笔关注；>= 3 笔预警", "%s 笔" % lending_related_count, status, message)

    if avg_balance < 0:
        risk_score = max(risk_score, 3)
        message = "月均结余为负"
        triggered_rules.append(message)
        status = "高危"
    else:
        message = ""
        status = "通过"
    _rule(rule_evaluations, "negative_balance", "月均结余", ">= 0 元通过；< 0 元高危", _money(avg_balance), status, message)

    if risk_score >= 3:
        risk_level = "高危"
        recommendation = "立即人工跟进并复核还款能力"
    elif risk_score == 2:
        risk_level = "预警"
        recommendation = "客户经理应在 3 个工作日内跟进"
    elif risk_score == 1:
        risk_level = "关注"
        recommendation = "保持观察，补充近期流水"
    else:
        risk_level = "正常"
        recommendation = "维持常规贷后监控"

    return {
        "risk_level": risk_level,
        "recommendation": recommendation,
        "triggered_rules": triggered_rules,
        "rule_evaluations": rule_evaluations,
    }
