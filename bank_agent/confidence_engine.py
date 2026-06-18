from __future__ import annotations

from typing import Iterable


LOW_CONFIDENCE_REVIEW_REASON = "Agent 置信度低，需要人工确认"


def _int_value(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _float_value(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _factor(code: str, label: str, status: str, score_delta: int, evidence: str) -> dict:
    return {
        "code": code,
        "label": label,
        "status": status,
        "score_delta": score_delta,
        "evidence": evidence,
    }


def _deduct(score: int, reasons: list[str], factors: list[dict], code: str, label: str, points: int, reason: str, evidence: str) -> int:
    reasons.append(reason)
    factors.append(_factor(code, label, "attention", -abs(points), evidence))
    return max(score - abs(points), 0)


def _pass(factors: list[dict], code: str, label: str, evidence: str) -> None:
    factors.append(_factor(code, label, "passed", 0, evidence))


def _document_text(missing_documents: Iterable[str]) -> str:
    documents = [str(item) for item in missing_documents or [] if item]
    return "、".join(documents) if documents else "无"


def evaluate_loan_confidence(
    statement_summary: dict,
    submitted_documents: Iterable[str],
    missing_documents: Iterable[str],
    credit_summary: dict,
    risk_result: dict | None = None,
    document_verification: dict | None = None,
) -> dict:
    statement_summary = statement_summary or {}
    credit_summary = credit_summary or {}
    risk_result = risk_result or {}
    document_verification = document_verification or {}

    score = 100
    reasons: list[str] = []
    factors: list[dict] = []

    transactions_count = _int_value(statement_summary.get("transactions_count"))
    months_count = _int_value(statement_summary.get("months_count"))
    avg_monthly_income = _float_value(statement_summary.get("avg_monthly_income"))
    credit_score = _float_value(credit_summary.get("score"))
    submitted_count = len(list(submitted_documents or []))
    missing_list = [str(item) for item in missing_documents or [] if item]
    income_gap_ratio = _float_value((risk_result.get("income_check") or {}).get("income_gap_ratio"))

    if transactions_count < 6:
        score = _deduct(
            score,
            reasons,
            factors,
            "statement_transactions",
            "流水交易笔数",
            30,
            "流水交易笔数不足，无法稳定判断收入与支出",
            "识别 %s 笔，建议至少 6 笔" % transactions_count,
        )
    else:
        _pass(factors, "statement_transactions", "流水交易笔数", "识别 %s 笔" % transactions_count)

    if months_count < 3:
        score = _deduct(
            score,
            reasons,
            factors,
            "statement_months",
            "流水覆盖月份",
            30,
            "流水覆盖不足，无法稳定观察收入连续性",
            "覆盖 %s 个月，建议至少 3 个月" % months_count,
        )
    else:
        _pass(factors, "statement_months", "流水覆盖月份", "覆盖 %s 个月" % months_count)

    if missing_list:
        score = _deduct(
            score,
            reasons,
            factors,
            "required_documents",
            "必需材料完整性",
            45,
            "缺少必需材料，Agent 只能做不完整判断",
            "缺少：%s；已提交 %s 份材料" % (_document_text(missing_list), submitted_count),
        )
    else:
        _pass(factors, "required_documents", "必需材料完整性", "必需材料齐全，已提交 %s 份" % submitted_count)

    if avg_monthly_income <= 0:
        score = _deduct(
            score,
            reasons,
            factors,
            "statement_income",
            "流水收入识别",
            25,
            "流水未识别到有效收入，收入真实性需要人工确认",
            "流水月均收入 %.2f 元" % avg_monthly_income,
        )
    else:
        _pass(factors, "statement_income", "流水收入识别", "流水月均收入 %.2f 元" % avg_monthly_income)

    if credit_score <= 0:
        score = _deduct(
            score,
            reasons,
            factors,
            "credit_score_presence",
            "征信评分完整性",
            25,
            "征信评分缺失，无法稳定判断信用风险",
            "征信评分 %.0f 分" % credit_score,
        )
    else:
        _pass(factors, "credit_score_presence", "征信评分完整性", "征信评分 %.0f 分" % credit_score)

    if income_gap_ratio > 0.5:
        score = _deduct(
            score,
            reasons,
            factors,
            "income_gap",
            "申报收入与流水一致性",
            20,
            "申报收入与流水收入差异较大，置信度降低",
            "收入差异比例 %.2f%%" % (income_gap_ratio * 100),
        )
    else:
        _pass(factors, "income_gap", "申报收入与流水一致性", "收入差异比例 %.2f%%" % (income_gap_ratio * 100))

    verification_status = document_verification.get("status") or ""
    if verification_status == "failed":
        score = _deduct(
            score,
            reasons,
            factors,
            "document_verification",
            "材料规格核验",
            40,
            "材料规格核验未通过，需要重新确认材料内容",
            "失败 %s 份，通过 %s 份"
            % (document_verification.get("failed_count") or 0, document_verification.get("passed_count") or 0),
        )
    elif verification_status == "passed":
        _pass(
            factors,
            "document_verification",
            "材料规格核验",
            "通过 %s 份材料核验" % (document_verification.get("passed_count") or 0),
        )

    if score >= 80:
        level = "high"
        level_label = "高"
    elif score >= 60:
        level = "medium"
        level_label = "中"
    else:
        level = "low"
        level_label = "低"

    return {
        "score": score,
        "level": level,
        "level_label": level_label,
        "low_confidence": level == "low",
        "reasons": reasons,
        "factors": factors,
    }
