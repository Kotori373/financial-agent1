from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.db import get_database_file, is_database_file, migrate_json_directory_records_once, read_json_records, write_json_records


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPORT_DIR = ROOT / "data" / "reports"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def get_report_dir() -> Path:
    configured = os.environ.get("BANK_AGENT_REPORT_DIR")
    return Path(configured) if configured else get_database_file()


def _type_slug(report_type: str) -> str:
    return report_type.replace("_", "-")


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _new_report_id(report_type: str) -> str:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return "%s-%s-%s" % (_type_slug(report_type), timestamp, uuid.uuid4().hex[:8])


def _safe_report_path(report_id: str, report_dir: Path) -> Path:
    if not SAFE_ID_RE.match(report_id or ""):
        raise ValueError("invalid report id")
    root = report_dir.resolve()
    path = (root / ("%s.json" % report_id)).resolve()
    if root not in path.parents:
        raise ValueError("invalid report path")
    return path


def _summary(record: dict) -> dict:
    return {
        "id": record.get("id"),
        "type": record.get("type"),
        "created_at": record.get("created_at"),
        "customer_name": record.get("customer_name"),
        "risk_level": record.get("risk_level"),
        "recommendation": record.get("recommendation"),
        "rule_version_id": record.get("rule_version_id") or "",
        "rule_version_number": record.get("rule_version_number") or "",
        "approval_policy_version_id": record.get("approval_policy_version_id") or "",
        "approval_policy_version_number": record.get("approval_policy_version_number") or "",
    }


def save_report(
    report_type: str,
    request_payload: dict,
    result: dict,
    report_dir: Optional[Path] = None,
) -> dict:
    report_dir = Path(report_dir) if report_dir else get_report_dir()

    risk_result = result.get("risk_result") or {}
    customer = result.get("customer") or {}
    rule_version = result.get("rule_version") or {}
    approval_policy_version = result.get("approval_policy_version") or {}
    record = {
        "id": _new_report_id(report_type),
        "type": report_type,
        "created_at": _now_text(),
        "customer_name": customer.get("name") or "",
        "risk_level": risk_result.get("risk_level") or "",
        "recommendation": risk_result.get("recommendation") or "",
        "rule_version_id": result.get("rule_version_id") or rule_version.get("id") or "",
        "rule_version_number": rule_version.get("version_number") or "",
        "rule_version": rule_version,
        "approval_policy_version_id": result.get("approval_policy_version_id") or approval_policy_version.get("id") or "",
        "approval_policy_version_number": approval_policy_version.get("version_number") or "",
        "approval_policy_version": approval_policy_version,
        "input": request_payload,
        "result": result,
    }

    if is_database_file(report_dir):
        if Path(report_dir).resolve() == get_database_file().resolve():
            migrate_json_directory_records_once("reports", DEFAULT_REPORT_DIR, report_dir, "id")
        reports = read_json_records("reports", report_dir)
        reports.append(record)
        write_json_records("reports", reports, report_dir, "id")
        return record

    report_dir.mkdir(parents=True, exist_ok=True)
    path = _safe_report_path(record["id"], report_dir)
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def list_reports(
    report_type: Optional[str] = None,
    risk_level: Optional[str] = None,
    report_dir: Optional[Path] = None,
) -> list:
    report_dir = Path(report_dir) if report_dir else get_report_dir()
    if is_database_file(report_dir):
        if Path(report_dir).resolve() == get_database_file().resolve():
            migrate_json_directory_records_once("reports", DEFAULT_REPORT_DIR, report_dir, "id")
        records = []
        for record in read_json_records("reports", report_dir):
            if report_type and record.get("type") != report_type:
                continue
            if risk_level and record.get("risk_level") != risk_level:
                continue
            records.append(_summary(record))
        return sorted(records, key=lambda item: item.get("created_at") or "", reverse=True)

    if not report_dir.exists():
        return []

    records = []
    for path in report_dir.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if report_type and record.get("type") != report_type:
            continue
        if risk_level and record.get("risk_level") != risk_level:
            continue
        records.append(_summary(record))
    return sorted(records, key=lambda item: item.get("created_at") or "", reverse=True)


def get_report(report_id: str, report_dir: Optional[Path] = None) -> dict:
    report_dir = Path(report_dir) if report_dir else get_report_dir()
    if is_database_file(report_dir):
        if not SAFE_ID_RE.match(report_id or ""):
            raise ValueError("invalid report id")
        if Path(report_dir).resolve() == get_database_file().resolve():
            migrate_json_directory_records_once("reports", DEFAULT_REPORT_DIR, report_dir, "id")
        for record in read_json_records("reports", report_dir):
            if record.get("id") == report_id:
                return record
        raise FileNotFoundError("report not found")

    path = _safe_report_path(report_id, report_dir)
    if not path.is_file():
        raise FileNotFoundError("report not found")
    return json.loads(path.read_text(encoding="utf-8"))
