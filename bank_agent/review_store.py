from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.db import get_database_file, is_database_file, migrate_json_records_once, read_json_records, write_json_records


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REVIEW_FILE = ROOT / "data" / "manual_reviews.json"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
REVIEW_DECISIONS = {"approved", "rejected", "request_documents"}
DECISION_LABELS = {
    "approved": "通过",
    "rejected": "拒绝",
    "request_documents": "退回补材料",
}
STRUCTURED_REVIEW_FIELDS = [
    {
        "code": "income_authenticity",
        "label": "收入真实性",
        "options": {
            "passed": "通过",
            "concern": "存疑",
            "failed": "不通过",
        },
    },
    {
        "code": "credit_consistency",
        "label": "征信一致性",
        "options": {
            "passed": "通过",
            "concern": "存疑",
            "failed": "不通过",
        },
    },
    {
        "code": "document_completeness",
        "label": "材料完整性",
        "options": {
            "complete": "完整",
            "needs_supplement": "需补充",
            "incomplete": "不完整",
        },
    },
    {
        "code": "loan_purpose_reasonableness",
        "label": "贷款用途合理性",
        "options": {
            "reasonable": "合理",
            "concern": "存疑",
            "unreasonable": "不合理",
        },
    },
]


def get_review_file() -> Path:
    configured = os.environ.get("BANK_AGENT_REVIEW_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _read_reviews(review_file: Path) -> list[dict]:
    if is_database_file(review_file):
        if Path(review_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("manual_reviews", DEFAULT_REVIEW_FILE, review_file, "id")
        return read_json_records("manual_reviews", review_file)
    if not review_file.exists():
        return []
    try:
        data = json.loads(review_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_reviews(reviews: list[dict], review_file: Path) -> None:
    if is_database_file(review_file):
        write_json_records("manual_reviews", reviews, review_file, "id")
        return
    review_file.parent.mkdir(parents=True, exist_ok=True)
    review_file.write_text(json.dumps(reviews, ensure_ascii=False, indent=2), encoding="utf-8")


def manual_review_schema() -> list[dict]:
    return [
        {
            "code": field["code"],
            "label": field["label"],
            "options": [
                {"value": value, "label": label}
                for value, label in field["options"].items()
            ],
        }
        for field in STRUCTURED_REVIEW_FIELDS
    ]


def normalize_structured_opinion(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("structured_opinion is required")

    normalized = {}
    for field in STRUCTURED_REVIEW_FIELDS:
        code = field["code"]
        raw_value = value.get(code)
        if isinstance(raw_value, dict):
            raw_value = raw_value.get("value")
        selected = str(raw_value or "").strip()
        if not selected:
            raise ValueError("structured_opinion.%s is required" % code)
        option_label = field["options"].get(selected)
        if not option_label:
            raise ValueError("structured_opinion.%s is invalid" % code)
        normalized[code] = {
            "value": selected,
            "label": option_label,
            "field_label": field["label"],
        }
    return normalized


def structured_review_summary(structured_opinion: dict) -> list[str]:
    normalized = normalize_structured_opinion(structured_opinion)
    return [
        "%s：%s" % (item["field_label"], item["label"])
        for item in normalized.values()
    ]


def save_manual_review(
    task: dict,
    decision: str,
    reviewer: str,
    comment: str,
    reviewer_user_id: str = "",
    reviewer_role: str = "",
    requested_documents: list[str] | None = None,
    structured_opinion: dict | None = None,
    review_file: Optional[Path] = None,
) -> dict:
    if decision not in REVIEW_DECISIONS:
        raise ValueError("decision must be approved, rejected, or request_documents")
    task_id = task.get("id") or ""
    report_id = task.get("report_id") or ""
    if not SAFE_ID_RE.match(task_id):
        raise ValueError("task id is invalid")
    if not SAFE_ID_RE.match(report_id):
        raise ValueError("report id is invalid")

    review_file = Path(review_file) if review_file else get_review_file()
    normalized_opinion = normalize_structured_opinion(structured_opinion)
    record = {
        "id": "manual-review-%s" % uuid.uuid4().hex[:12],
        "task_id": task_id,
        "report_id": report_id,
        "customer_name": task.get("customer_name") or "",
        "risk_level": task.get("risk_level") or "",
        "approval_step_id": task.get("approval_step_id") or "",
        "approval_step_order": task.get("approval_step_order") or "",
        "approval_role": task.get("approval_role") or "",
        "approval_role_label": task.get("assignee_role") or "",
        "reviewer_user_id": reviewer_user_id or "",
        "reviewer_role": reviewer_role or task.get("approval_role") or "",
        "decision": decision,
        "decision_label": DECISION_LABELS[decision],
        "reviewer": (reviewer or "").strip() or "客户经理",
        "comment": (comment or "").strip(),
        "structured_opinion": normalized_opinion,
        "structured_summary": structured_review_summary(normalized_opinion),
        "requested_documents": list(requested_documents or []),
        "created_at": _now_text(),
    }
    reviews = _read_reviews(review_file)
    reviews.append(record)
    _write_reviews(reviews, review_file)
    return record


def list_manual_reviews(
    report_id: Optional[str] = None,
    task_id: Optional[str] = None,
    review_file: Optional[Path] = None,
) -> list[dict]:
    review_file = Path(review_file) if review_file else get_review_file()
    reviews = _read_reviews(review_file)
    if report_id:
        reviews = [item for item in reviews if item.get("report_id") == report_id]
    if task_id:
        reviews = [item for item in reviews if item.get("task_id") == task_id]
    return sorted(reviews, key=lambda item: item.get("created_at") or "", reverse=True)
