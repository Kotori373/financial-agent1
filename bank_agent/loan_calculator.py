from __future__ import annotations


def _round_money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def _safe_ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return 0.0
    return round(float(numerator) / float(denominator), 4)


def monthly_payment(principal: float, annual_rate_percent: float, months: int) -> float:
    """Calculate equal-installment monthly payment."""
    principal = float(principal)
    annual_rate_percent = float(annual_rate_percent)
    months = int(months)

    if principal <= 0:
        raise ValueError("principal must be greater than 0")
    if months <= 0:
        raise ValueError("months must be greater than 0")
    if annual_rate_percent < 0:
        raise ValueError("annual_rate_percent cannot be negative")

    monthly_rate = annual_rate_percent / 100 / 12
    if monthly_rate == 0:
        return _round_money(principal / months)

    factor = (1 + monthly_rate) ** months
    payment = principal * monthly_rate * factor / (factor - 1)
    return _round_money(payment)


def analyze_loan(
    loan_amount: float,
    annual_rate_percent: float,
    term_months: int,
    monthly_income: float,
    existing_monthly_debt: float = 0,
) -> dict:
    payment = monthly_payment(loan_amount, annual_rate_percent, term_months)
    total_repayment = _round_money(payment * int(term_months))
    total_interest = _round_money(total_repayment - float(loan_amount))
    monthly_income = float(monthly_income)
    existing_monthly_debt = float(existing_monthly_debt or 0)

    return {
        "loan_amount": _round_money(loan_amount),
        "annual_rate_percent": round(float(annual_rate_percent), 4),
        "term_months": int(term_months),
        "monthly_payment": payment,
        "total_interest": total_interest,
        "total_repayment": total_repayment,
        "monthly_income": _round_money(monthly_income),
        "existing_monthly_debt": _round_money(existing_monthly_debt),
        "payment_to_income_ratio": _safe_ratio(payment, monthly_income),
        "debt_to_income_ratio": _safe_ratio(payment + existing_monthly_debt, monthly_income),
    }
