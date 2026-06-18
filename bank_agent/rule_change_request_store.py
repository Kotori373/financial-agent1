from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.audit_store import append_audit_event
from bank_agent.rule_config import get_rule_config_path, load_rule_config, save_rule_config, validate_rule_config
from bank_agent.rule_version_store import create_rule_version, get_rule_version_file, summarize_rule_version


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RULE_CHANGE_REQUEST_FILE = ROOT / "data" / "rule_change_requests.json"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
REQUEST_STATUSES = {"pending", "approved", "rejected"}
APPROVAL_ROLES = {"risk_reviewer", "compliance_reviewer"}


def get_rule_change_request_file() -> Path:
    configured = os.environ.get("BANK_AGENT_RULE_CHANGE_REQUEST_FILE")
    return Path(configured) if configured else DEFAULT_RULE_CHANGE_REQUEST_FILE


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _read_requests(request_file: Path) -> list[dict]:
    if not request_file.exists():
        return []
    try:
        data = json.loads(request_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_requests(requests: list[dict], request_file: Path) -> None:
    request_file.parent.mkdir(parents=True, exist_ok=True)
    request_file.write_text(json.dumps(requests, ensure_ascii=False, indent=2), encoding="utf-8")


def _new_request_id(requests: list[dict]) -> str:
    return "rule-change-request-%06d" % (len(requests) + 1)


def _diff_values(before, after, prefix: str = "") -> list[dict]:
    if isinstance(before, dict) and isinstance(after, dict):
        changes = []
        for key in sorted(set(before.keys()) | set(after.keys())):
            path = "%s.%s" % (prefix, key) if prefix else str(key)
            if key not in before:
                changes.append({"path": path, "before": None, "after": deepcopy(after[key])})
            elif key not in after:
                changes.append({"path": path, "before": deepcopy(before[key]), "after": None})
            else:
                changes.extend(_diff_values(before[key], after[key], path))
        return changes
    if before != after:
        return [{"path": prefix, "before": deepcopy(before), "after": deepcopy(after)}]
    return []


def summarize_rule_change_request(record: dict) -> dict:
    return {
        "id": record.get("id") or "",
        "status": record.get("status") or "",
        "created_at": record.get("created_at") or "",
        "updated_at": record.get("updated_at") or "",
        "requester": record.get("requester") or "",
        "requester_role": record.get("requester_role") or "",
        "summary": record.get("summary") or "",
        "impact": record.get("impact") or "",
        "changed_count": len(record.get("change_summary") or []),
        "change_summary": deepcopy(record.get("change_summary") or []),
        "approver": record.get("approver") or "",
        "approver_role": record.get("approver_role") or "",
        "approved_at": record.get("approved_at") or "",
        "rejected_at": record.get("rejected_at") or "",
        "approval_comment": record.get("approval_comment") or "",
        "rule_version": deepcopy(record.get("rule_version") or {}),
    }


def _find_request(request_id: str, request_file: Path) -> tuple[list[dict], dict]:
    if not SAFE_ID_RE.match(request_id or ""):
        raise ValueError("rule change request id is invalid")
    requests = _read_requests(request_file)
    for record in requests:
        if record.get("id") == request_id:
            return requests, record
    raise FileNotFoundError("rule change request not found")


def _require_approval_role(role: str) -> None:
    if role not in APPROVAL_ROLES:
        raise PermissionError("only risk reviewer or compliance reviewer can approve rule changes")


def create_rule_change_request(
    config: dict,
    requester: str,
    requester_role: str = "",
    summary: str = "",
    impact: str = "",
    current_config: Optional[dict] = None,
    request_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    validated = deepcopy(validate_rule_config(config))
    current_config = deepcopy(validate_rule_config(current_config or load_rule_config()))
    request_file = Path(request_file) if request_file else get_rule_change_request_file()
    requests = _read_requests(request_file)
    now = _now_text()
    change_summary = _diff_values(current_config, validated)
    record = {
        "id": _new_request_id(requests),
        "status": "pending",
        "created_at": now,
        "updated_at": now,
        "requester": requester or "operator",
        "requester_role": requester_role or "",
        "summary": summary or "规则变更申请",
        "impact": impact or "",
        "current_config_snapshot": current_config,
        "proposed_config_snapshot": validated,
        "change_summary": change_summary,
        "changed_count": len(change_summary),
        "approver": "",
        "approver_role": "",
        "approved_at": "",
        "rejected_at": "",
        "approval_comment": "",
        "rule_version": {},
    }
    requests.append(record)
    _write_requests(requests, request_file)
    append_audit_event(
        event_type="rule_change_requested",
        title="提交规则变更申请",
        detail=record["summary"],
        actor=record["requester"],
        after_status="pending",
        metadata={
            "rule_change_request_id": record["id"],
            "requester_role": record["requester_role"],
            "changed_count": len(change_summary),
        },
        audit_file=audit_file,
    )
    return summarize_rule_change_request(record)


def list_rule_change_requests(
    status: Optional[str] = None,
    request_file: Optional[Path] = None,
    limit: Optional[int] = None,
) -> list[dict]:
    if status and status not in REQUEST_STATUSES:
        raise ValueError("status is invalid")
    request_file = Path(request_file) if request_file else get_rule_change_request_file()
    records = _read_requests(request_file)
    if status:
        records = [record for record in records if record.get("status") == status]
    records = sorted(records, key=lambda item: (item.get("created_at") or "", item.get("id") or ""), reverse=True)
    if limit is not None:
        records = records[: int(limit)]
    return [summarize_rule_change_request(record) for record in records]


def get_rule_change_request(request_id: str, request_file: Optional[Path] = None) -> dict:
    request_file = Path(request_file) if request_file else get_rule_change_request_file()
    _, record = _find_request(request_id, request_file)
    return deepcopy(record)


def approve_rule_change_request(
    request_id: str,
    approver: str,
    approver_role: str,
    comment: str = "",
    request_file: Optional[Path] = None,
    rule_config_path: Optional[Path] = None,
    version_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    _require_approval_role(approver_role)
    request_file = Path(request_file) if request_file else get_rule_change_request_file()
    rule_config_path = get_rule_config_path(rule_config_path)
    version_file = Path(version_file) if version_file else get_rule_version_file()
    requests, record = _find_request(request_id, request_file)
    if record.get("status") != "pending":
        raise ValueError("only pending rule change requests can be approved")

    previous_config = load_rule_config(rule_config_path)
    proposed_config = validate_rule_config(record.get("proposed_config_snapshot") or {})
    saved_config = save_rule_config(proposed_config, path=rule_config_path)
    rule_version = create_rule_version(
        saved_config,
        operator=approver or "approver",
        summary="规则变更审批发布：%s" % (record.get("summary") or record.get("id") or ""),
        previous_config=previous_config,
        version_file=version_file,
    )
    now = _now_text()
    record["status"] = "approved"
    record["updated_at"] = now
    record["approved_at"] = now
    record["approver"] = approver or "approver"
    record["approver_role"] = approver_role
    record["approval_comment"] = comment or ""
    record["rule_version"] = summarize_rule_version(rule_version)
    _write_requests(requests, request_file)
    append_audit_event(
        event_type="rule_change_approved",
        title="审批通过并发布规则变更",
        detail=comment or record.get("summary") or "",
        actor=record["approver"],
        before_status="pending",
        after_status="approved",
        metadata={
            "rule_change_request_id": record["id"],
            "approver_role": approver_role,
            "rule_version_id": rule_version.get("id") or "",
            "version_number": rule_version.get("version_number") or 0,
            "changed_count": len(rule_version.get("change_summary") or []),
        },
        audit_file=audit_file,
    )
    return summarize_rule_change_request(record)


def reject_rule_change_request(
    request_id: str,
    reviewer: str,
    reviewer_role: str,
    comment: str = "",
    request_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    _require_approval_role(reviewer_role)
    request_file = Path(request_file) if request_file else get_rule_change_request_file()
    requests, record = _find_request(request_id, request_file)
    if record.get("status") != "pending":
        raise ValueError("only pending rule change requests can be rejected")
    now = _now_text()
    record["status"] = "rejected"
    record["updated_at"] = now
    record["rejected_at"] = now
    record["approver"] = reviewer or "reviewer"
    record["approver_role"] = reviewer_role
    record["approval_comment"] = comment or ""
    _write_requests(requests, request_file)
    append_audit_event(
        event_type="rule_change_rejected",
        title="驳回规则变更申请",
        detail=comment or record.get("summary") or "",
        actor=record["approver"],
        before_status="pending",
        after_status="rejected",
        metadata={
            "rule_change_request_id": record["id"],
            "reviewer_role": reviewer_role,
            "changed_count": len(record.get("change_summary") or []),
        },
        audit_file=audit_file,
    )
    return summarize_rule_change_request(record)
