from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from bank_agent.approval_flow import ROLE_LABELS


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_USER_FILE = ROOT / "config" / "users.json"

DEFAULT_USER_DIRECTORY = {
    "roles": [
        {"role": "customer_manager", "label": "客户经理", "data_scope": "own"},
        {"role": "risk_reviewer", "label": "风险经理", "data_scope": "assigned"},
        {"role": "branch_manager", "label": "分行主管", "data_scope": "branch"},
        {"role": "compliance_reviewer", "label": "合规复核", "data_scope": "assigned"},
    ],
    "branches": [
        {"id": "branch-shanghai", "name": "上海分行"},
    ],
    "departments": [
        {"id": "dept-retail", "name": "零售信贷部", "branch_id": "branch-shanghai"},
        {"id": "dept-risk", "name": "风险管理部", "branch_id": "branch-shanghai"},
        {"id": "dept-compliance", "name": "合规管理部", "branch_id": "branch-shanghai"},
    ],
    "users": [
        {"id": "customer-manager-a", "name": "客户经理A", "role": "customer_manager", "department_id": "dept-retail"},
        {"id": "risk-manager-a", "name": "风险经理A", "role": "risk_reviewer", "department_id": "dept-risk"},
        {"id": "branch-manager-a", "name": "分行主管A", "role": "branch_manager", "department_id": "dept-risk"},
        {"id": "compliance-reviewer-a", "name": "合规专员A", "role": "compliance_reviewer", "department_id": "dept-compliance"},
    ],
}


def get_user_file() -> Path:
    configured = os.environ.get("BANK_AGENT_USER_FILE")
    return Path(configured) if configured else DEFAULT_USER_FILE


def load_user_directory(path: Optional[Path] = None) -> dict:
    path = Path(path) if path else get_user_file()
    if not path.exists():
        return DEFAULT_USER_DIRECTORY
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return DEFAULT_USER_DIRECTORY
    if not isinstance(data, dict):
        return DEFAULT_USER_DIRECTORY
    return {
        "roles": data.get("roles") if isinstance(data.get("roles"), list) else DEFAULT_USER_DIRECTORY["roles"],
        "branches": data.get("branches") if isinstance(data.get("branches"), list) else DEFAULT_USER_DIRECTORY["branches"],
        "departments": data.get("departments") if isinstance(data.get("departments"), list) else DEFAULT_USER_DIRECTORY["departments"],
        "users": data.get("users") if isinstance(data.get("users"), list) else DEFAULT_USER_DIRECTORY["users"],
    }


def _role_configs(directory: Optional[dict] = None) -> dict:
    directory = directory or load_user_directory()
    return {item.get("role"): item for item in directory.get("roles") or [] if item.get("role")}


def _department_configs(directory: Optional[dict] = None) -> dict:
    directory = directory or load_user_directory()
    return {item.get("id"): item for item in directory.get("departments") or [] if item.get("id")}


def _branch_configs(directory: Optional[dict] = None) -> dict:
    directory = directory or load_user_directory()
    return {item.get("id"): item for item in directory.get("branches") or [] if item.get("id")}


def _with_user_metadata(user: dict, directory: Optional[dict] = None) -> dict:
    directory = directory or load_user_directory()
    role = user.get("role") or ""
    role_config = _role_configs(directory).get(role) or {}
    departments = _department_configs(directory)
    branches = _branch_configs(directory)
    department = departments.get(user.get("department_id") or "") or {}
    branch_id = user.get("branch_id") or department.get("branch_id") or ""
    branch = branches.get(branch_id) or {}
    return dict(
        user,
        role_label=role_config.get("label") or ROLE_LABELS.get(role, role),
        data_scope=user.get("data_scope") or role_config.get("data_scope") or "assigned",
        department_id=user.get("department_id") or "",
        department_name=department.get("name") or user.get("department_name") or "",
        branch_id=branch_id,
        branch_name=branch.get("name") or user.get("branch_name") or "",
    )


def list_users() -> list[dict]:
    directory = load_user_directory()
    return [_with_user_metadata(user, directory) for user in directory.get("users") or []]


def list_roles() -> list[dict]:
    return list(load_user_directory().get("roles") or [])


def list_departments() -> list[dict]:
    return list(load_user_directory().get("departments") or [])


def list_branches() -> list[dict]:
    return list(load_user_directory().get("branches") or [])


def get_user(user_id: Optional[str]) -> dict:
    user_id = str(user_id or "").strip()
    if not user_id:
        raise ValueError("reviewer_user_id is required")
    directory = load_user_directory()
    for user in directory.get("users") or []:
        if user["id"] == user_id:
            return _with_user_metadata(user, directory)
    raise ValueError("reviewer_user_id is invalid")


def _task_required_role(application: dict) -> str:
    task = application.get("current_task") or {}
    return task.get("approval_role") or application.get("approval_role") or ""


def _assigned_role_matches(user: dict, application: dict) -> bool:
    required_role = _task_required_role(application)
    if required_role and required_role == user.get("role"):
        return True
    assigned = application.get("assigned_reviewer") or (application.get("current_task") or {}).get("assignee_role") or ""
    return bool(assigned and assigned in {user.get("role_label"), user.get("role")})


def can_user_view_application(user: dict, application: dict) -> bool:
    if not user:
        return True
    data_scope = user.get("data_scope") or "assigned"
    if data_scope == "all":
        return True
    if data_scope == "own":
        return application.get("owner_user_id") == user.get("id") or application.get("customer_manager_id") == user.get("id")
    if data_scope == "assigned":
        return _assigned_role_matches(user, application)
    if data_scope == "branch":
        branch_id = user.get("branch_id") or ""
        return bool(branch_id and application.get("branch_id") == branch_id)
    return False


def filter_applications_for_user(applications: list[dict], user: Optional[dict]) -> list[dict]:
    if not user:
        return applications
    return [application for application in applications if can_user_view_application(user, application)]
