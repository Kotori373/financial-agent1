from __future__ import annotations

import csv
from datetime import datetime
from collections import defaultdict
from io import StringIO
from typing import Dict, Iterable, List


LENDING_KEYWORDS = (
    "loan",
    "credit card",
    "repayment",
    "borrow",
    "网贷",
    "借贷",
    "贷款",
    "还款",
    "信用卡",
)


def _parse_amount(value) -> float:
    text = str(value or "0").strip().replace(",", "")
    return float(text or 0)


def _normalize_date(value: str) -> str:
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return text


def _record_from_row(row: dict) -> dict:
    return {
        "date": _normalize_date(row.get("date") or ""),
        "description": (row.get("description") or "").strip(),
        "amount": _parse_amount(row.get("amount")),
        "type": (row.get("type") or "").strip().lower(),
    }


def _parse_dict_csv(csv_text: str, delimiter: str) -> List[dict]:
    reader = csv.DictReader(StringIO(csv_text.strip()), delimiter=delimiter)
    if not reader.fieldnames:
        return []
    fields = {field.strip().lower() for field in reader.fieldnames if field}
    if not {"date", "amount", "type"}.issubset(fields):
        return []

    records = []
    for row in reader:
        if not row:
            continue
        normalized = {str(key).strip().lower(): value for key, value in row.items() if key}
        records.append(_record_from_row(normalized))
    return records


def _parse_space_table(csv_text: str) -> List[dict]:
    records = []
    lines = [line.strip() for line in csv_text.splitlines() if line.strip()]
    if not lines:
        return records

    for index, line in enumerate(lines):
        parts = line.split()
        if index == 0 and parts and parts[0].lower() == "date":
            continue
        if len(parts) < 4:
            continue
        records.append(
            {
                "date": _normalize_date(parts[0]),
                "description": " ".join(parts[1:-2]),
                "amount": _parse_amount(parts[-2]),
                "type": parts[-1].lower(),
            }
        )
    return records


def parse_csv_transactions(csv_text: str) -> List[dict]:
    text = (csv_text or "").strip()
    if not text:
        return []

    if "," in text.splitlines()[0]:
        records = _parse_dict_csv(text, ",")
        if records:
            return records

    if "\t" in text.splitlines()[0]:
        records = _parse_dict_csv(text, "\t")
        if records:
            return records

    return _parse_space_table(text)


def _month_key(date_text: str) -> str:
    if not date_text or len(date_text) < 7:
        return "unknown"
    return date_text[:7]


def _is_income(record: dict) -> bool:
    record_type = str(record.get("type") or "").lower()
    if record_type == "income":
        return True
    if record_type == "expense":
        return False
    return float(record.get("amount") or 0) >= 0


def _is_lending_related(description: str) -> bool:
    lowered = description.lower()
    return any(keyword in lowered for keyword in LENDING_KEYWORDS)


def analyze_transactions(records: Iterable[dict]) -> dict:
    records = list(records or [])
    income_by_month: Dict[str, float] = defaultdict(float)
    expense_by_month: Dict[str, float] = defaultdict(float)
    abnormal_transactions = []
    lending_related = []

    for record in records:
        amount = float(record.get("amount") or 0)
        description = str(record.get("description") or "")
        month = _month_key(str(record.get("date") or ""))

        if _is_income(record):
            income_by_month[month] += abs(amount)
        else:
            expense_by_month[month] += abs(amount)

        if not _is_income(record) and abs(amount) >= 10000:
            abnormal_transactions.append(
                {
                    "date": record.get("date", ""),
                    "description": description,
                    "amount": amount,
                }
            )
        if _is_lending_related(description):
            lending_related.append(
                {
                    "date": record.get("date", ""),
                    "description": description,
                    "amount": amount,
                }
            )

    months = sorted(set(income_by_month.keys()) | set(expense_by_month.keys()))
    month_count = len(months)

    total_income = sum(income_by_month.values())
    total_expense = sum(expense_by_month.values())
    avg_income = total_income / month_count if month_count else 0
    avg_expense = total_expense / month_count if month_count else 0
    balances = [income_by_month[m] - expense_by_month[m] for m in months]

    last_three_income = [income_by_month[m] for m in months[-3:]]
    if last_three_income and sum(last_three_income) > 0:
        avg_recent_income = sum(last_three_income) / len(last_three_income)
        recent_income_volatility = (max(last_three_income) - min(last_three_income)) / avg_recent_income
    else:
        recent_income_volatility = 0

    income_decline_ratio = 0
    if len(months) >= 4:
        recent = [income_by_month[m] for m in months[-2:]]
        baseline = [income_by_month[m] for m in months[:-2]]
        recent_avg = sum(recent) / len(recent)
        baseline_avg = sum(baseline) / len(baseline) if baseline else 0
        if baseline_avg > 0 and recent_avg < baseline_avg:
            income_decline_ratio = (baseline_avg - recent_avg) / baseline_avg

    return {
        "transactions_count": len(records),
        "months_count": month_count,
        "total_income": round(total_income, 2),
        "total_expense": round(total_expense, 2),
        "avg_monthly_income": round(avg_income, 2),
        "avg_monthly_expense": round(avg_expense, 2),
        "avg_monthly_balance": round((sum(balances) / month_count) if month_count else 0, 2),
        "recent_income_volatility": round(recent_income_volatility, 4),
        "income_decline_ratio": round(income_decline_ratio, 4),
        "abnormal_transactions_count": len(abnormal_transactions),
        "abnormal_transactions": abnormal_transactions[:10],
        "lending_related_count": len(lending_related),
        "lending_related_transactions": lending_related[:10],
        "monthly_income": {month: round(income_by_month[month], 2) for month in months},
        "monthly_expense": {month: round(expense_by_month[month], 2) for month in months},
    }
