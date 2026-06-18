from __future__ import annotations

import os
from math import isfinite
from typing import Optional

from bank_agent.audit_trail import build_loan_audit_trail
from bank_agent.confidence_engine import evaluate_loan_confidence
from bank_agent.decision_engine import build_loan_agent_decision
from bank_agent.loan_calculator import analyze_loan
from bank_agent.ollama_client import OllamaClient
from bank_agent.repayment_analyzer import analyze_repayments
from bank_agent.report_generator import generate_report
from bank_agent.risk_engine import evaluate_loan_review, evaluate_post_loan
from bank_agent.rule_config import validate_rule_config
from bank_agent.statement_analyzer import analyze_transactions, parse_csv_transactions


VALID_LOAN_TYPES = {"personal", "business"}


def _as_number(value, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be a number" % field)
    if not isfinite(number):
        raise ValueError("%s must be finite" % field)
    return number


def _require_positive(value, field: str) -> float:
    number = _as_number(value, field)
    if number <= 0:
        raise ValueError("%s must be greater than 0" % field)
    return number


def _require_non_negative(value, field: str) -> float:
    number = _as_number(value, field)
    if number < 0:
        raise ValueError("%s cannot be negative" % field)
    return number


def _require_non_negative_int(value, field: str) -> int:
    number = _require_non_negative(value, field)
    if int(number) != number:
        raise ValueError("%s must be an integer" % field)
    return int(number)


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError("%s must be a boolean" % field)
    return value


def _validate_transactions(transactions, field: str = "statement") -> None:
    if not transactions:
        raise ValueError("%s must contain at least one transaction" % field)
    for index, record in enumerate(transactions, start=1):
        if not record.get("date"):
            raise ValueError("%s transaction %s missing date" % (field, index))
        _as_number(record.get("amount"), "%s transaction %s amount" % (field, index))


def _validate_credit_summary(payload: dict) -> dict:
    credit_summary = payload.get("credit_summary")
    if not isinstance(credit_summary, dict):
        raise ValueError("credit_summary must be provided")

    return {
        "score": _require_positive(credit_summary.get("score"), "credit_summary.score"),
        "overdue_count_24m": _require_non_negative_int(
            credit_summary.get("overdue_count_24m"),
            "credit_summary.overdue_count_24m",
        ),
        "active_loan_count": _require_non_negative_int(
            credit_summary.get("active_loan_count"),
            "credit_summary.active_loan_count",
        ),
        "credit_card_utilization": _require_non_negative(
            credit_summary.get("credit_card_utilization"),
            "credit_summary.credit_card_utilization",
        ),
        "inquiry_count_3m": _require_non_negative_int(
            credit_summary.get("inquiry_count_3m"),
            "credit_summary.inquiry_count_3m",
        ),
        "has_enforcement_record": _require_bool(
            credit_summary.get("has_enforcement_record"),
            "credit_summary.has_enforcement_record",
        ),
    }


def _validate_loan_review_payload(payload: dict, transactions) -> tuple[dict, dict]:
    loan_type = payload.get("loan_type") or "personal"
    if loan_type not in VALID_LOAN_TYPES:
        raise ValueError("loan_type must be personal or business")

    loan = payload.get("loan") or {}
    _require_positive(loan.get("amount"), "loan.amount")
    _require_non_negative(loan.get("annual_rate_percent"), "loan.annual_rate_percent")
    _require_positive(loan.get("term_months"), "loan.term_months")
    _require_positive(loan.get("monthly_income"), "loan.monthly_income")
    _require_non_negative(loan.get("existing_monthly_debt", 0), "loan.existing_monthly_debt")
    credit_summary = _validate_credit_summary(payload)
    _validate_transactions(transactions)
    return loan, credit_summary


def _validate_post_loan_payload(payload: dict, transactions) -> list:
    _validate_transactions(transactions)
    repayments = payload.get("repayments")
    if not isinstance(repayments, list) or not repayments:
        raise ValueError("repayments must contain at least one repayment record")
    for index, record in enumerate(repayments, start=1):
        if not record.get("due_date"):
            raise ValueError("repayments record %s missing due_date" % index)
        _require_positive(record.get("amount"), "repayments record %s amount" % index)
    return repayments


def _build_locked_conclusion(risk_result: dict) -> dict:
    return {
        "risk_level": risk_result.get("risk_level"),
        "recommendation": risk_result.get("recommendation"),
        "triggered_rules": risk_result.get("triggered_rules") or [],
    }


def _transactions_from_payload(payload: dict):
    if payload.get("statement_csv") is not None:
        if not isinstance(payload["statement_csv"], str):
            raise ValueError("statement_csv must be text")
        return parse_csv_transactions(payload["statement_csv"])
    return payload.get("transactions") or []


def _build_ollama_client(use_ollama: bool) -> Optional[OllamaClient]:
    if not use_ollama:
        return None
    return OllamaClient(
        model=os.environ.get("BANK_AGENT_OLLAMA_MODEL", "qwen3:1.7b"),
        base_url=os.environ.get("BANK_AGENT_OLLAMA_URL", "http://localhost:11434"),
    )


def parse_statement_preview(payload: dict, preview_limit: int = 5) -> dict:
    transactions = _transactions_from_payload(payload)
    _validate_transactions(transactions)
    summary = analyze_transactions(transactions)
    return {
        "transactions_count": len(transactions),
        "columns": ["date", "description", "amount", "type"],
        "preview": transactions[:preview_limit],
        "summary": summary,
    }


def run_loan_review(
    payload: dict,
    use_ollama: bool = False,
    rules_config: Optional[dict] = None,
    approval_policy_config: Optional[dict] = None,
) -> dict:
    customer = payload.get("customer") or {}
    loan_type = payload.get("loan_type") or "personal"
    transactions = _transactions_from_payload(payload)
    loan, credit_summary = _validate_loan_review_payload(payload, transactions)

    statement_summary = analyze_transactions(transactions)
    loan_metrics = analyze_loan(
        loan_amount=loan.get("amount", 0),
        annual_rate_percent=loan.get("annual_rate_percent", 0),
        term_months=loan.get("term_months", 1),
        monthly_income=loan.get("monthly_income", 0),
        existing_monthly_debt=loan.get("existing_monthly_debt", 0),
    )
    risk_result = evaluate_loan_review(
        loan_type=loan_type,
        loan_metrics=loan_metrics,
        statement_summary=statement_summary,
        submitted_documents=payload.get("submitted_documents") or [],
        credit_summary=credit_summary,
        rules_config=rules_config,
    )
    document_verification = payload.get("document_verification") if isinstance(payload.get("document_verification"), dict) else None
    agent_confidence = evaluate_loan_confidence(
        statement_summary=statement_summary,
        submitted_documents=payload.get("submitted_documents") or [],
        missing_documents=risk_result.get("missing_documents") or [],
        credit_summary=credit_summary,
        risk_result=risk_result,
        document_verification=document_verification,
    )
    agent_decision = build_loan_agent_decision(
        loan_type,
        risk_result,
        document_verification=document_verification,
        agent_confidence=agent_confidence,
        loan_amount=loan.get("amount", 0),
        credit_summary=credit_summary,
        approval_policy_config=approval_policy_config,
    )
    audit_trail = build_loan_audit_trail(
        payload=payload,
        transactions=transactions,
        statement_summary=statement_summary,
        loan_metrics=loan_metrics,
        credit_summary=credit_summary,
        risk_result=risk_result,
        agent_confidence=agent_confidence,
        agent_decision=agent_decision,
        use_ollama=use_ollama,
    )
    data = {
        "customer": customer,
        "loan_type": loan_type,
        "loan_metrics": loan_metrics,
        "credit_summary": credit_summary,
        "statement_summary": statement_summary,
        "risk_result": risk_result,
        "agent_confidence": agent_confidence,
        "agent_decision": agent_decision,
        "audit_trail": audit_trail,
        "locked_conclusion": _build_locked_conclusion(risk_result),
    }
    if document_verification:
        data["document_verification"] = document_verification
    report_result = generate_report("loan_review", data, _build_ollama_client(use_ollama))
    return dict(data, **report_result)


def _sandbox_result_summary(result: dict) -> dict:
    risk = result.get("risk_result") or {}
    return {
        "risk_level": risk.get("risk_level"),
        "risk_score": risk.get("risk_score"),
        "recommendation": risk.get("recommendation"),
        "triggered_rules": risk.get("triggered_rules") or [],
        "score_details": risk.get("score_details") or [],
        "rule_evaluations": risk.get("rule_evaluations") or [],
    }


def _compare_sandbox_results(current: dict, sandbox: dict) -> dict:
    current_rules = current.get("triggered_rules") or []
    sandbox_rules = sandbox.get("triggered_rules") or []
    current_rule_set = set(current_rules)
    sandbox_rule_set = set(sandbox_rules)
    current_score = int(current.get("risk_score") or 0)
    sandbox_score = int(sandbox.get("risk_score") or 0)

    return {
        "risk_level_change": "%s -> %s" % (current.get("risk_level"), sandbox.get("risk_level")),
        "risk_score_change": "%s -> %s" % (current_score, sandbox_score),
        "risk_score_delta": sandbox_score - current_score,
        "added_triggered_rules": [rule for rule in sandbox_rules if rule not in current_rule_set],
        "removed_triggered_rules": [rule for rule in current_rules if rule not in sandbox_rule_set],
    }


def run_rules_sandbox(payload: dict) -> dict:
    loan_review_payload = payload.get("loan_review_payload")
    if not isinstance(loan_review_payload, dict):
        raise ValueError("loan_review_payload must be provided")

    rules_config = payload.get("rules_config")
    if not isinstance(rules_config, dict):
        raise ValueError("rules_config must be provided")
    validated_config = validate_rule_config(rules_config)

    current_result = _sandbox_result_summary(run_loan_review(loan_review_payload, use_ollama=False))
    sandbox_result = _sandbox_result_summary(
        run_loan_review(loan_review_payload, use_ollama=False, rules_config=validated_config)
    )

    return {
        "current": current_result,
        "sandbox": sandbox_result,
        "comparison": _compare_sandbox_results(current_result, sandbox_result),
    }


def run_post_loan_monitor(payload: dict, use_ollama: bool = False) -> dict:
    customer = payload.get("customer") or {}
    transactions = _transactions_from_payload(payload)
    repayments = _validate_post_loan_payload(payload, transactions)

    statement_summary = analyze_transactions(transactions)
    repayment_summary = analyze_repayments(repayments, as_of=payload.get("as_of"))
    risk_result = evaluate_post_loan(repayment_summary, statement_summary)
    data = {
        "customer": customer,
        "statement_summary": statement_summary,
        "repayment_summary": repayment_summary,
        "risk_result": risk_result,
        "locked_conclusion": _build_locked_conclusion(risk_result),
    }
    report_result = generate_report("post_loan", data, _build_ollama_client(use_ollama))
    return dict(data, **report_result)
