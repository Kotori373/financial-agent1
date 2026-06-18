from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Optional

from bank_agent.approval_flow import ROLE_LABELS, mark_step_decision
from bank_agent.approval_policy import load_approval_policy
from bank_agent.approval_policy_version_store import ensure_approval_policy_version_for_config, summarize_approval_policy_version
from bank_agent.agent import run_loan_review
from bank_agent.application_store import (
    get_application_by_report_id,
    upsert_application_from_report,
    update_application_from_manual_review,
)
from bank_agent.audit_store import append_audit_event, get_audit_file
from bank_agent.document_store import save_document_upload
from bank_agent.document_verifier import verify_document_uploads
from bank_agent.permission_matrix import load_permission_matrix, role_can_handle_task, task_required_role as permission_task_required_role
from bank_agent.permission_matrix_version_store import (
    ensure_permission_matrix_version_for_config,
    summarize_permission_matrix_version,
)
from bank_agent.report_store import get_report, save_report
from bank_agent.review_store import REVIEW_DECISIONS, normalize_structured_opinion, save_manual_review
from bank_agent.rule_config import load_rule_config
from bank_agent.rule_version_store import ensure_rule_version_for_config, summarize_rule_version
from bank_agent.task_store import (
    create_agent_task_from_report,
    create_document_request_task_from_review,
    create_manual_review_task_from_approval_step,
    list_agent_tasks,
    update_agent_task,
)
from bank_agent.user_directory import get_user

ACTIONABLE_TASK_STATUSES = {"open", "overdue"}


def _find_task(task_id: str, task_file: Optional[Path]) -> dict:
    for task in list_agent_tasks(task_file=task_file):
        if task.get("id") == task_id:
            return task
    raise FileNotFoundError("agent task not found")


def _resolve_application_file(
    application_file: Optional[Path],
    task_file: Optional[Path],
    report_dir: Optional[Path] = None,
) -> Optional[Path]:
    if application_file:
        return Path(application_file)
    if task_file:
        return Path(task_file).parent / "applications.json"
    if report_dir:
        return Path(report_dir).parent / "applications.json"
    return None


def _resolve_audit_file(
    audit_file: Optional[Path],
    task_file: Optional[Path],
    report_dir: Optional[Path] = None,
) -> Optional[Path]:
    if audit_file:
        return Path(audit_file)
    if task_file:
        return Path(task_file).parent / "audit_events.json"
    if report_dir:
        return Path(report_dir).parent / "audit_events.json"
    return get_audit_file()


def _resolve_rule_version_file(
    rule_version_file: Optional[Path],
    task_file: Optional[Path],
    report_dir: Optional[Path] = None,
) -> Optional[Path]:
    if rule_version_file:
        return Path(rule_version_file)
    if task_file:
        return Path(task_file).parent / "rule_versions.json"
    if report_dir:
        return Path(report_dir).parent / "rule_versions.json"
    return None


def _resolve_approval_policy_version_file(
    approval_policy_version_file: Optional[Path],
    task_file: Optional[Path],
    report_dir: Optional[Path] = None,
) -> Optional[Path]:
    if approval_policy_version_file:
        return Path(approval_policy_version_file)
    if task_file:
        return Path(task_file).parent / "approval_policy_versions.json"
    if report_dir:
        return Path(report_dir).parent / "approval_policy_versions.json"
    return None


def _resolve_permission_matrix_version_file(
    permission_matrix_version_file: Optional[Path],
    task_file: Optional[Path],
    report_dir: Optional[Path] = None,
) -> Optional[Path]:
    if permission_matrix_version_file:
        return Path(permission_matrix_version_file)
    if task_file:
        return Path(task_file).parent / "permission_matrix_versions.json"
    if report_dir:
        return Path(report_dir).parent / "permission_matrix_versions.json"
    return None


def _bind_rule_version(result: dict, rule_version: dict) -> dict:
    summary = summarize_rule_version(rule_version)
    result["rule_version"] = summary
    result["rule_version_id"] = summary.get("id") or ""
    return result


def _bind_approval_policy_version(result: dict, approval_policy_version: dict) -> dict:
    summary = summarize_approval_policy_version(approval_policy_version)
    result["approval_policy_version"] = summary
    result["approval_policy_version_id"] = summary.get("id") or ""
    return result


def _application_context(report_id: str, application_file: Optional[Path]) -> dict:
    try:
        application = get_application_by_report_id(report_id, application_file=application_file)
    except (FileNotFoundError, ValueError):
        return {"application_id": "", "root_report_id": ""}
    return {
        "application_id": application.get("application_id") or "",
        "root_report_id": application.get("root_report_id") or "",
    }


def _record_task_completed(task: dict, application_context: dict, audit_file: Optional[Path], actor: str = "system") -> None:
    if not audit_file:
        return
    permission_matrix_version = task.get("permission_matrix_version") or {}
    append_audit_event(
        event_type="task_completed",
        title="完成待办",
        detail=task.get("title") or task.get("task_type") or "",
        report_id=task.get("report_id") or "",
        task_id=task.get("id") or "",
        actor=actor,
        metadata={
            "permission_matrix_version_id": permission_matrix_version.get("id") or "",
            "permission_matrix_version_number": permission_matrix_version.get("version_number") or 0,
        },
        audit_file=audit_file,
        event_key="task_completed:%s" % (task.get("id") or ""),
        **application_context,
    )


def _record_task_reminded(
    task: dict,
    current_user: dict,
    comment: str,
    application_context: dict,
    audit_file: Optional[Path],
) -> dict | None:
    if not audit_file:
        return None
    permission_matrix_version = current_user.get("permission_matrix_version") or {}
    return append_audit_event(
        event_type="task_reminded",
        title="发送待办催办",
        detail=comment or "%s 已超时，请尽快处理" % (task.get("title") or task.get("task_type") or "-"),
        report_id=task.get("report_id") or "",
        task_id=task.get("id") or "",
        actor=current_user.get("name") or current_user.get("id") or "system",
        before_status=task.get("status") or "",
        after_status=task.get("status") or "",
        metadata={
            "comment": comment or "",
            "due_at": task.get("due_at") or "",
            "current_user_id": current_user.get("id") or "",
            "current_user_name": current_user.get("name") or "",
            "permission_matrix_version_id": permission_matrix_version.get("id") or "",
            "permission_matrix_version_number": permission_matrix_version.get("version_number") or 0,
        },
        audit_file=audit_file,
    )


def _record_document_upload_events(
    uploads: list[dict],
    application_context: dict,
    audit_file: Optional[Path],
) -> None:
    if not audit_file:
        return
    for upload in uploads:
        append_audit_event(
            event_type="document_uploaded",
            title="上传补充材料",
            detail="%s：%s" % (upload.get("document_code") or "-", upload.get("file_name") or "-"),
            report_id=upload.get("report_id") or "",
            task_id=upload.get("task_id") or "",
            metadata={
                "document_code": upload.get("document_code"),
                "file_name": upload.get("file_name"),
                "size_bytes": upload.get("size_bytes"),
            },
            audit_file=audit_file,
            event_key="document_uploaded:%s" % (upload.get("id") or ""),
            **application_context,
        )


def _record_document_verification_event(
    report_id: str,
    task_id: str,
    document_verification: dict,
    application_context: dict,
    audit_file: Optional[Path],
) -> None:
    if not audit_file:
        return
    status = document_verification.get("status")
    event_type = "document_verification_passed" if status == "passed" else "document_verification_failed"
    append_audit_event(
        event_type=event_type,
        title="材料规格核验",
        detail="通过 %s 份，不通过 %s 份" % (
            document_verification.get("passed_count") or 0,
            document_verification.get("failed_count") or 0,
        ),
        report_id=report_id,
        task_id=task_id,
        metadata={"verification_status": status, "items": document_verification.get("items") or []},
        audit_file=audit_file,
        event_key="%s:%s:%s" % (event_type, task_id, status or "unknown"),
        **application_context,
    )


def _validate_document_uploads(document_uploads) -> list[dict]:
    if not isinstance(document_uploads, list) or not document_uploads:
        raise ValueError("document_uploads must contain at least one uploaded document")

    uploads = []
    for item in document_uploads:
        if not isinstance(item, dict):
            raise ValueError("document_uploads must contain uploaded document objects")
        uploads.append(item)
    return uploads


def _requested_document_codes(task: dict) -> set[str]:
    return {item.get("code") for item in task.get("requested_documents") or [] if item.get("code")}


def _merge_documents(existing_documents, added_documents: list[str]) -> list[str]:
    merged = []
    for item in list(existing_documents or []) + added_documents:
        if isinstance(item, str) and item not in merged:
            merged.append(item)
    return merged


def _task_summary(task: Optional[dict]) -> Optional[dict]:
    if not task:
        return None
    return {
        "id": task.get("id"),
        "title": task.get("title"),
        "type": task.get("task_type"),
        "status": task.get("status"),
        "report_id": task.get("report_id"),
        "application_status": task.get("application_status"),
        "status_label": task.get("status_label"),
    }


def _report_summary(report: Optional[dict]) -> Optional[dict]:
    if not report:
        return None
    return {
        "id": report.get("id"),
        "created_at": report.get("created_at"),
        "risk_level": report.get("risk_level"),
        "recommendation": report.get("recommendation"),
    }


def _verification_by_key(document_verification: dict) -> dict:
    items = document_verification.get("items") or []
    return {
        (item.get("document_code"), item.get("file_name")): item
        for item in items
    }


def _upload_flow_items(saved_uploads: list[dict], document_verification: dict) -> list[dict]:
    verification_by_key = _verification_by_key(document_verification)
    items = []
    for upload in saved_uploads:
        verification = verification_by_key.get((upload.get("document_code"), upload.get("file_name"))) or {}
        items.append(
            {
                "id": upload.get("id"),
                "document_code": upload.get("document_code"),
                "label": verification.get("label") or upload.get("document_code"),
                "file_name": upload.get("file_name"),
                "size_bytes": upload.get("size_bytes"),
                "created_at": upload.get("created_at"),
                "status": verification.get("status") or "unknown",
                "summary": verification.get("summary") or "",
                "issues": verification.get("issues") or [],
            }
        )
    return items


def _remaining_documents(next_task: Optional[dict]) -> list[str]:
    if not next_task or next_task.get("task_type") != "document_request":
        return []
    return [
        item.get("code")
        for item in next_task.get("requested_documents") or []
        if item.get("code")
    ]


def _application_status(result: Optional[dict], fallback_task: Optional[dict]) -> str:
    decision = (result or {}).get("agent_decision") or {}
    return decision.get("application_status") or (fallback_task or {}).get("application_status") or ""


def _validate_requested_documents(value) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError("requested_documents must contain at least one document code")
    documents = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("requested_documents must contain document code strings")
        code = item.strip()
        if code not in documents:
            documents.append(code)
    return documents


def _role_label(role: str, fallback: str = "") -> str:
    return ROLE_LABELS.get(role) or fallback or role


def _task_required_role(task: dict) -> str:
    return permission_task_required_role(task)


def _user_for_action(user_id, field_name: str) -> dict:
    try:
        return get_user(user_id)
    except ValueError as exc:
        message = str(exc)
        if message == "reviewer_user_id is required":
            raise ValueError("%s is required" % field_name)
        if message == "reviewer_user_id is invalid":
            raise ValueError("%s is invalid" % field_name)
        raise


def _operation_label(operation: str) -> str:
    labels = {
        "complete_task": "标记已处理",
        "resubmit_documents": "补充材料",
        "remind_task": "催办",
        "manual_review": "人工复核",
    }
    return labels.get(operation) or operation


def _record_task_permission_denied(
    task: dict,
    current_user: dict,
    required_role: str,
    operation: str,
    application_context: dict,
    audit_file: Optional[Path],
    permission: Optional[dict] = None,
) -> None:
    if not audit_file:
        return
    permission = permission or {}
    permission_matrix_version = permission.get("permission_matrix_version") or {}
    required_role = permission.get("expected_role") or required_role
    submitted_role = permission.get("submitted_role") or current_user.get("role") or ""
    expected_label = permission.get("expected_role_label") or _role_label(required_role, task.get("assignee_role") or "")
    submitted_label = permission.get("submitted_role_label") or _role_label(submitted_role)
    reason = permission.get("reason") or (
        "当前岗位为 %s(%s)，该待办需要 %s(%s)" % (
            submitted_label,
            submitted_role,
            expected_label,
            required_role,
        )
    )
    append_audit_event(
        event_type="task_permission_denied",
        title="待办处理权限不匹配",
        detail="操作 %s 被拒绝：%s" % (
            _operation_label(operation),
            reason,
        ),
        report_id=task.get("report_id") or "",
        task_id=task.get("id") or "",
        actor=current_user.get("name") or current_user.get("id") or "system",
        before_status=task.get("status") or "",
        after_status=task.get("status") or "",
        metadata={
            "operation": operation,
            "task_type": task.get("task_type") or "",
            "expected_role": required_role,
            "submitted_role": submitted_role,
            "expected_role_label": expected_label,
            "submitted_role_label": submitted_label,
            "current_user_id": current_user.get("id") or "",
            "current_user_name": current_user.get("name") or "",
            "reason_code": permission.get("reason_code") or "",
            "reason": permission.get("reason") or "",
            "permission_matrix_version_id": permission_matrix_version.get("id") or "",
            "permission_matrix_version_number": permission_matrix_version.get("version_number") or 0,
        },
        audit_file=audit_file,
        **application_context,
    )


def _current_permission_matrix_version(version_file: Optional[Path]) -> tuple[dict, dict]:
    matrix = load_permission_matrix()
    version = ensure_permission_matrix_version_for_config(
        matrix,
        operator="system",
        summary="当前权限矩阵基线",
        version_file=version_file,
    )
    return matrix, summarize_permission_matrix_version(version)


def _authorize_task_action(
    task: dict,
    current_user_id,
    operation: str,
    application_context: dict,
    audit_file: Optional[Path],
    permission_matrix_version_file: Optional[Path] = None,
) -> dict:
    current_user = _user_for_action(current_user_id, "current_user_id")
    matrix, permission_matrix_version = _current_permission_matrix_version(permission_matrix_version_file)
    permission = role_can_handle_task(current_user.get("role") or "", operation, task, matrix=matrix)
    permission["permission_matrix_version"] = permission_matrix_version
    if not permission.get("allowed"):
        required_role = permission.get("expected_role") or _task_required_role(task)
        _record_task_permission_denied(
            task,
            current_user,
            required_role,
            operation,
            application_context,
            audit_file,
            permission=permission,
        )
        raise ValueError(
            permission.get("reason")
            or "当前用户岗位无权处理该待办：当前岗位为 %s(%s)，该待办需要 %s(%s)"
            % (
                _role_label(current_user.get("role") or ""),
                current_user.get("role") or "",
                _role_label(required_role, task.get("assignee_role") or ""),
                required_role,
            )
        )
    current_user = dict(current_user)
    current_user["permission_matrix_version"] = permission_matrix_version
    return current_user


def _record_approval_role_mismatch(
    payload: dict,
    task: dict,
    application_context: dict,
    audit_file: Optional[Path],
    mismatch_field: str = "reviewer_role",
    detail: str = "",
) -> None:
    if not audit_file:
        return
    expected = task.get("approval_role") or ""
    submitted = str(payload.get("reviewer_role") or "").strip()
    expected_label = _role_label(expected, task.get("assignee_role") or "")
    submitted_label = _role_label(submitted)
    reviewer = str(payload.get("reviewer") or "").strip()
    append_audit_event(
        event_type="approval_role_mismatch",
        title="审批角色不匹配",
        detail=detail
        or "当前节点要求 %s(%s)，提交岗位为 %s(%s)" % (
            expected_label,
            expected,
            submitted_label,
            submitted,
        ),
        report_id=task.get("report_id") or "",
        task_id=task.get("id") or "",
        actor=reviewer or submitted or "system",
        before_status=task.get("status") or "",
        after_status=task.get("status") or "",
        metadata={
            "expected_role": expected,
            "submitted_role": submitted,
            "expected_role_label": expected_label,
            "submitted_role_label": submitted_label,
            "reviewer": reviewer,
            "decision": payload.get("decision") or "",
            "mismatch_field": mismatch_field,
        },
        audit_file=audit_file,
        **application_context,
    )


def _reviewer_role(
    payload: dict,
    task: dict,
    application_context: Optional[dict] = None,
    audit_file: Optional[Path] = None,
) -> str:
    role = str(payload.get("reviewer_role") or "").strip()
    expected = task.get("approval_role") or ""
    if role and expected and role != expected:
        _record_approval_role_mismatch(payload, task, application_context or {}, audit_file)
        raise ValueError(
            "提交岗位与当前审批角色不匹配：当前节点要求 %s(%s)，提交岗位为 %s(%s)"
            % (_role_label(expected, task.get("assignee_role") or ""), expected, _role_label(role), role)
        )

    expected_label = _role_label(expected, task.get("assignee_role") or "")
    reviewer = str(payload.get("reviewer") or "").strip()
    if expected and expected_label and expected_label not in reviewer:
        detail = "当前节点要求 %s(%s)，复核人填写为 %s" % (
            expected_label,
            expected,
            reviewer or "-",
        )
        _record_approval_role_mismatch(
            payload,
            task,
            application_context or {},
            audit_file,
            mismatch_field="reviewer",
            detail=detail,
        )
        raise ValueError("复核人必须填写当前审批角色：%s" % detail)
    return role or expected


def _reviewer_user(payload: dict) -> dict:
    return get_user(payload.get("reviewer_user_id"))


def _manual_review_flow_summary(old_task: dict, review: dict, next_task: Optional[dict]) -> dict:
    if next_task and next_task.get("task_type") == "manual_review":
        final_status = "manual_review_required"
    elif review.get("decision") == "request_documents":
        final_status = "waiting_documents"
    else:
        final_status = review.get("decision")
    return {
        "original_task": {
            "id": old_task.get("id"),
            "title": old_task.get("title"),
            "report_id": old_task.get("report_id"),
            "status_after": old_task.get("status"),
        },
        "review": {
            "id": review.get("id"),
            "decision": review.get("decision"),
            "decision_label": review.get("decision_label"),
            "reviewer": review.get("reviewer"),
            "comment": review.get("comment"),
            "structured_opinion": review.get("structured_opinion") or {},
            "structured_summary": review.get("structured_summary") or [],
            "requested_documents": review.get("requested_documents") or [],
            "created_at": review.get("created_at"),
        },
        "next_task": _task_summary(next_task),
        "final_status": final_status,
        "approval_step_id": review.get("approval_step_id") or "",
        "approval_role_label": review.get("approval_role_label") or "",
    }


def _flow_summary(
    original_task: dict,
    saved_uploads: list[dict],
    document_verification: dict,
    resubmitted: bool,
    old_task: dict,
    next_task: Optional[dict],
    new_report: Optional[dict],
    result: Optional[dict],
) -> dict:
    return {
        "original_task": {
            "id": original_task.get("id"),
            "title": original_task.get("title"),
            "report_id": original_task.get("report_id"),
            "status_before": original_task.get("status"),
            "status_after": old_task.get("status"),
        },
        "uploads": _upload_flow_items(saved_uploads, document_verification),
        "verification_status": document_verification.get("status"),
        "resubmitted": resubmitted,
        "new_report": _report_summary(new_report),
        "next_task": _task_summary(next_task),
        "remaining_documents": _remaining_documents(next_task),
        "final_application_status": _application_status(result, next_task or old_task),
    }


def complete_agent_task(
    task_id: str,
    payload,
    task_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    task_file = Path(task_file) if task_file else None
    application_file = _resolve_application_file(application_file, task_file)
    audit_file = _resolve_audit_file(audit_file, task_file)
    permission_matrix_version_file = _resolve_permission_matrix_version_file(None, task_file)
    task = _find_task(task_id, task_file)
    if task.get("status") not in ACTIONABLE_TASK_STATUSES:
        raise ValueError("only open or overdue tasks can be completed")
    if not isinstance(payload, dict):
        raise ValueError("task completion payload must be an object")
    if payload.get("status") != "done":
        raise ValueError("status must be done")

    context = _application_context(task.get("report_id") or "", application_file)
    current_user = _authorize_task_action(
        task,
        payload.get("current_user_id"),
        "complete_task",
        context,
        audit_file,
        permission_matrix_version_file,
    )
    completed = update_agent_task(task_id, "done", task_file=task_file)
    completed_for_audit = dict(completed, permission_matrix_version=current_user.get("permission_matrix_version") or {})
    _record_task_completed(completed_for_audit, context, audit_file, actor=current_user.get("name") or "system")
    return {
        "completed": True,
        "task": completed,
        "actor": current_user,
    }


def remind_agent_task(
    task_id: str,
    payload,
    task_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    task_file = Path(task_file) if task_file else None
    application_file = _resolve_application_file(application_file, task_file)
    audit_file = _resolve_audit_file(audit_file, task_file)
    permission_matrix_version_file = _resolve_permission_matrix_version_file(None, task_file)
    task = _find_task(task_id, task_file)
    if task.get("status") != "overdue":
        raise ValueError("only overdue tasks can be reminded")
    if not isinstance(payload, dict):
        raise ValueError("task reminder payload must be an object")

    context = _application_context(task.get("report_id") or "", application_file)
    current_user = _authorize_task_action(
        task,
        payload.get("current_user_id"),
        "remind_task",
        context,
        audit_file,
        permission_matrix_version_file,
    )
    comment = str(payload.get("comment") or "").strip()
    event = _record_task_reminded(task, current_user, comment, context, audit_file)
    return {
        "reminded": True,
        "task": task,
        "event": event,
    }


def process_manual_review_task(
    task_id: str,
    payload,
    task_file: Optional[Path] = None,
    review_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    task_file = Path(task_file) if task_file else None
    review_file = Path(review_file) if review_file else None
    application_file = _resolve_application_file(application_file, task_file)
    audit_file = _resolve_audit_file(audit_file, task_file)
    permission_matrix_version_file = _resolve_permission_matrix_version_file(None, task_file)
    task = _find_task(task_id, task_file)
    if task.get("task_type") != "manual_review":
        raise ValueError("only manual_review tasks can be reviewed")
    if task.get("status") not in ACTIONABLE_TASK_STATUSES:
        raise ValueError("only open or overdue tasks can be reviewed")
    if not isinstance(payload, dict):
        raise ValueError("manual review payload must be an object")

    decision = payload.get("decision")
    if decision not in REVIEW_DECISIONS:
        raise ValueError("decision must be approved, rejected, or request_documents")
    comment = str(payload.get("comment") or "").strip()
    if not comment:
        raise ValueError("comment is required")
    requested_documents = []
    if decision == "request_documents":
        requested_documents = _validate_requested_documents(payload.get("requested_documents"))
    reviewer_user = _reviewer_user(payload)
    payload = dict(payload)
    payload["reviewer"] = reviewer_user["name"]
    payload["reviewer_role"] = reviewer_user["role"]
    context = _application_context(task.get("report_id") or "", application_file)
    reviewer_role = _reviewer_role(payload, task, context, audit_file)
    current_user = _authorize_task_action(
        task,
        reviewer_user["id"],
        "manual_review",
        context,
        audit_file,
        permission_matrix_version_file,
    )
    structured_opinion = normalize_structured_opinion(payload.get("structured_opinion"))

    review = save_manual_review(
        task=task,
        decision=decision,
        reviewer=reviewer_user["name"],
        comment=comment,
        reviewer_user_id=reviewer_user["id"],
        reviewer_role=reviewer_role,
        requested_documents=requested_documents,
        structured_opinion=structured_opinion,
        review_file=review_file,
    )
    old_task = update_agent_task(task_id, "done", task_file=task_file)
    next_task = None
    approval_flow = old_task.get("approval_flow") or {}
    if approval_flow and old_task.get("approval_step_id"):
        approval_flow = mark_step_decision(
            approval_flow,
            step_id=old_task.get("approval_step_id") or "",
            decision=decision,
            reviewer=review.get("reviewer") or "",
            comment=review.get("comment") or "",
            reviewed_at=review.get("created_at") or "",
        )
    if decision == "request_documents":
        next_task = create_document_request_task_from_review(
            manual_task=old_task,
            review=review,
            requested_documents=requested_documents,
            task_file=task_file,
        )
    elif decision == "approved" and approval_flow.get("status") == "pending":
        next_task = create_manual_review_task_from_approval_step(
            old_task,
            approval_flow=approval_flow,
            source_review_id=review.get("id") or "",
            task_file=task_file,
        )
    old_task_for_audit = dict(old_task, permission_matrix_version=current_user.get("permission_matrix_version") or {})
    _record_task_completed(old_task_for_audit, context, audit_file, actor=review.get("reviewer") or "system")
    application = update_application_from_manual_review(
        review,
        next_task=next_task,
        application_file=application_file,
        audit_file=audit_file,
    )

    return {
        "reviewed": True,
        "old_task": old_task,
        "review": review,
        "next_task": next_task,
        "application": application,
        "flow_summary": _manual_review_flow_summary(old_task, review, next_task),
    }


def resubmit_document_task(
    task_id: str,
    document_uploads,
    current_user_id: Optional[str] = None,
    use_ollama: bool = False,
    task_file: Optional[Path] = None,
    report_dir: Optional[Path] = None,
    rule_version_file: Optional[Path] = None,
    approval_policy_version_file: Optional[Path] = None,
    document_dir: Optional[Path] = None,
    document_index_file: Optional[Path] = None,
    application_file: Optional[Path] = None,
    audit_file: Optional[Path] = None,
) -> dict:
    task_file = Path(task_file) if task_file else None
    report_dir = Path(report_dir) if report_dir else None
    rule_version_file = _resolve_rule_version_file(rule_version_file, task_file, report_dir)
    approval_policy_version_file = _resolve_approval_policy_version_file(approval_policy_version_file, task_file, report_dir)
    document_dir = Path(document_dir) if document_dir else None
    document_index_file = Path(document_index_file) if document_index_file else None
    application_file = _resolve_application_file(application_file, task_file, report_dir)
    audit_file = _resolve_audit_file(audit_file, task_file, report_dir)
    permission_matrix_version_file = _resolve_permission_matrix_version_file(None, task_file, report_dir)
    task = _find_task(task_id, task_file)
    if task.get("task_type") != "document_request":
        raise ValueError("only document_request tasks can be resubmitted")
    if task.get("status") not in ACTIONABLE_TASK_STATUSES:
        raise ValueError("only open or overdue tasks can be resubmitted")

    context = _application_context(task.get("report_id") or "", application_file)
    current_user = _authorize_task_action(
        task,
        current_user_id,
        "resubmit_documents",
        context,
        audit_file,
        permission_matrix_version_file,
    )
    uploads = _validate_document_uploads(document_uploads)
    requested_codes = _requested_document_codes(task)
    original_report = get_report(task.get("report_id"), report_dir=report_dir)
    original_payload = original_report.get("input") or {}
    saved_uploads = []
    for upload in uploads:
        document_code = upload.get("document_code")
        if document_code not in requested_codes:
            raise ValueError("document_code is not requested for this task")
        saved_uploads.append(
            save_document_upload(
                report_id=original_report.get("id"),
                task_id=task_id,
                document_code=document_code,
                file_name=upload.get("file_name"),
                content_type=upload.get("content_type") or "",
                content_base64=upload.get("content_base64"),
                document_dir=document_dir,
                index_file=document_index_file,
            )
        )

    _record_document_upload_events(saved_uploads, context, audit_file)
    document_verification = verify_document_uploads(saved_uploads)
    _record_document_verification_event(
        original_report.get("id") or "",
        task_id,
        document_verification,
        context,
        audit_file,
    )
    passed_documents = [
        item["document_code"]
        for item in document_verification.get("items") or []
        if item.get("status") == "passed"
    ]
    if not passed_documents:
        flow_summary = _flow_summary(
            original_task=task,
            saved_uploads=saved_uploads,
            document_verification=document_verification,
            resubmitted=False,
            old_task=task,
            next_task=task,
            new_report=None,
            result=None,
        )
        return {
            "resubmitted": False,
            "old_task": task,
            "next_task": task,
            "new_report": None,
            "result": None,
            "document_uploads": saved_uploads,
            "document_verification": document_verification,
            "flow_summary": flow_summary,
        }

    payload = deepcopy(original_payload)
    payload["submitted_documents"] = _merge_documents(payload.get("submitted_documents"), passed_documents)
    payload["document_verification"] = document_verification
    payload["source_report_id"] = original_report.get("id")
    payload["source_task_id"] = task_id

    rule_version = ensure_rule_version_for_config(load_rule_config(), version_file=rule_version_file)
    approval_policy_version = ensure_approval_policy_version_for_config(
        load_approval_policy(),
        version_file=approval_policy_version_file,
    )
    result = run_loan_review(
        payload,
        use_ollama=use_ollama,
        rules_config=rule_version.get("config_snapshot") or load_rule_config(),
        approval_policy_config=approval_policy_version.get("config_snapshot") or load_approval_policy(),
    )
    _bind_rule_version(result, rule_version)
    _bind_approval_policy_version(result, approval_policy_version)
    new_report = save_report("loan_review", payload, result, report_dir=report_dir)
    result["report_record"] = {
        "id": new_report["id"],
        "created_at": new_report["created_at"],
    }

    old_task = update_agent_task(task_id, "done", task_file=task_file)
    old_task_for_audit = dict(old_task, permission_matrix_version=current_user.get("permission_matrix_version") or {})
    _record_task_completed(old_task_for_audit, context, audit_file, actor=current_user.get("name") or "system")
    next_task = create_agent_task_from_report(new_report, task_file=task_file)
    if next_task:
        result["agent_task"] = next_task
    application = upsert_application_from_report(
        new_report,
        task=next_task,
        application_file=application_file,
        audit_file=audit_file,
    )
    flow_summary = _flow_summary(
        original_task=task,
        saved_uploads=saved_uploads,
        document_verification=document_verification,
        resubmitted=True,
        old_task=old_task,
        next_task=next_task,
        new_report=new_report,
        result=result,
    )

    return {
        "resubmitted": True,
        "old_task": old_task,
        "next_task": next_task,
        "new_report": new_report,
        "result": result,
        "document_uploads": saved_uploads,
        "document_verification": document_verification,
        "application": application,
        "flow_summary": flow_summary,
    }
