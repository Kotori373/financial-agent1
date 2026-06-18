from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Optional


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    return datetime.strptime(value[:10], "%Y-%m-%d").date()


def analyze_repayments(records: Iterable[dict], as_of: Optional[str] = None) -> dict:
    records = list(records or [])
    as_of_date = _parse_date(as_of) or date.today()
    max_overdue_days = 0
    overdue_count = 0
    total_due_amount = 0.0

    for record in records:
        due_date = _parse_date(record.get("due_date"))
        paid_date = _parse_date(record.get("paid_date"))
        amount = float(record.get("amount") or 0)
        total_due_amount += amount

        if not due_date:
            continue
        compare_date = paid_date or as_of_date
        overdue_days = max((compare_date - due_date).days, 0)
        status = str(record.get("status") or "").lower()
        if overdue_days > 0 or status == "overdue":
            overdue_count += 1
            max_overdue_days = max(max_overdue_days, overdue_days)

    return {
        "records_count": len(records),
        "max_overdue_days": max_overdue_days,
        "overdue_count": overdue_count,
        "total_due_amount": round(total_due_amount, 2),
    }
