from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Optional

from bank_agent.approval_flow import ROLE_LABELS


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PERMISSION_MATRIX_FILE = ROOT / "config" / "permission_matrix.json"

ACTION_LABELS = {
    "complete_task": "标记已处理",
    "resubmit_documents": "补充材料",
    "manual_review": "人工复核",
    "remind_task": "催办",
}

TASK_TYPE_LABELS = {
    "document_request": "补充申请材料",
    "manual_review": "人工复核",
}

ROLE_BY_LABEL = {label: role for role, label in ROLE_LABELS.items()}


def get_permission_matrix_file() -> Path:
    configured = os.environ.get("BANK_AGENT_PERMISSION_MATRIX_FILE")
    return Path(configured) if configured else DEFAULT_PERMISSION_MATRIX_FILE


def _code_value(value) -> str:
    if isinstance(value, dict):
        return str(value.get("code") or "").strip()
    return str(value or "").strip()


def _validate_codes(values, allowed: set[str], field_name: str, role: str) -> list[str]:
    if not isinstance(values, list):
        raise ValueError("%s for %s must be a list" % (field_name, role))
    result = []
    for value in values:
        code = _code_value(value)
        if code not in allowed:
            raise ValueError("unknown %s %s for role %s" % (field_name[:-1], code, role))
        if code not in result:
            result.append(code)
    return result


def validate_permission_matrix(data: dict) -> dict:
    roles = data.get("roles") if isinstance(data, dict) else None
    if isinstance(roles, list):
        roles = {str(item.get("role") or "").strip(): item for item in roles if isinstance(item, dict)}
    if not isinstance(roles, dict) or not roles:
        raise ValueError("permission matrix config must contain roles")

    normalized_roles = {}
    for role, config in roles.items():
        role = str(role or "").strip()
        if role not in ROLE_LABELS:
            raise ValueError("unknown role %s in permission matrix" % role)
        if not isinstance(config, dict):
            raise ValueError("permission matrix role %s must be an object" % role)

        normalized_roles[role] = {
            "label": str(config.get("label") or ROLE_LABELS[role]),
            "actions": _validate_codes(config.get("actions"), set(ACTION_LABELS), "actions", role),
            "task_types": _validate_codes(config.get("task_types"), set(TASK_TYPE_LABELS), "task_types", role),
            "approval_roles": _validate_codes(config.get("approval_roles"), set(ROLE_LABELS), "approval_roles", role),
            "can_view_all_tasks": bool(config.get("can_view_all_tasks")),
        }

    return {
        "version": int(data.get("version") or 1),
        "roles": normalized_roles,
    }


def load_permission_matrix(config_file: Optional[Path] = None) -> dict:
    path = Path(config_file) if config_file else get_permission_matrix_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError("permission matrix config is invalid JSON") from exc

    validated = validate_permission_matrix(data)
    return {
        **validated,
        "actions": ACTION_LABELS,
        "task_types": TASK_TYPE_LABELS,
    }


def save_permission_matrix(config: dict, config_file: Optional[Path] = None) -> dict:
    path = Path(config_file) if config_file else get_permission_matrix_file()
    validated = deepcopy(validate_permission_matrix(config))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(validated, ensure_ascii=False, indent=2), encoding="utf-8")
    return validated


def _role_label(role: str) -> str:
    if not role:
        return ""
    return ROLE_LABELS.get(role) or role


def task_required_role(task: dict) -> str:
    task = task or {}
    if task.get("task_type") == "document_request":
        return "customer_manager"
    if task.get("approval_role"):
        return str(task.get("approval_role") or "")
    return ROLE_BY_LABEL.get(task.get("assignee_role") or "", "")


def role_can_handle_task(role: str, action: str, task: dict, matrix: Optional[dict] = None) -> dict:
    matrix = matrix or load_permission_matrix()
    task = task or {}
    role = str(role or "").strip()
    action = str(action or "").strip()
    task_type = str(task.get("task_type") or "").strip()
    expected_role = task_required_role(task)
    role_config = (matrix.get("roles") or {}).get(role)
    expected_label = _role_label(expected_role)
    submitted_label = _role_label(role)

    def result(allowed: bool, reason_code: str = "", reason: str = "") -> dict:
        return {
            "allowed": allowed,
            "reason_code": reason_code,
            "reason": reason,
            "action": action,
            "action_label": (matrix.get("actions") or {}).get(action) or action,
            "task_type": task_type,
            "task_type_label": (matrix.get("task_types") or {}).get(task_type) or task_type,
            "expected_role": expected_role,
            "expected_role_label": expected_label,
            "submitted_role": role,
            "submitted_role_label": submitted_label,
        }

    if not role_config:
        return result(False, "unknown_role", "当前岗位未配置权限：%s(%s)" % (submitted_label or "-", role or "-"))
    if action not in ACTION_LABELS:
        return result(False, "unknown_action", "未知待办操作：%s" % (action or "-"))
    if expected_role and role != expected_role:
        return result(
            False,
            "role_mismatch",
            "当前用户岗位无权处理该待办：当前岗位为 %s(%s)，该待办需要 %s(%s)"
            % (submitted_label, role, expected_label, expected_role),
        )
    if action not in role_config["actions"]:
        return result(
            False,
            "action_not_allowed",
            "当前岗位无权执行该操作：%s(%s) 不能执行 %s" % (submitted_label, role, ACTION_LABELS[action]),
        )
    if task_type and task_type not in role_config["task_types"]:
        return result(
            False,
            "task_type_not_allowed",
            "当前岗位无权处理该待办类型：%s(%s) 不能处理 %s"
            % (submitted_label, role, TASK_TYPE_LABELS.get(task_type) or task_type),
        )
    if expected_role and expected_role not in role_config["approval_roles"]:
        return result(
            False,
            "approval_role_not_allowed",
            "当前岗位无权处理该审批角色：%s(%s)" % (expected_label, expected_role),
        )
    return result(True)


def view_permission_matrix(config_file: Optional[Path] = None) -> dict:
    matrix = load_permission_matrix(config_file)
    roles = []
    for role, config in (matrix.get("roles") or {}).items():
        roles.append(
            {
                "role": role,
                "label": config["label"],
                "actions": [
                    {"code": action, "label": matrix["actions"][action]}
                    for action in config.get("actions") or []
                ],
                "task_types": [
                    {"code": task_type, "label": matrix["task_types"][task_type]}
                    for task_type in config.get("task_types") or []
                ],
                "approval_roles": [
                    {"code": approval_role, "label": _role_label(approval_role)}
                    for approval_role in config.get("approval_roles") or []
                ],
                "can_view_all_tasks": bool(config.get("can_view_all_tasks")),
            }
        )
    return {
        "version": matrix["version"],
        "roles": roles,
        "actions": [
            {"code": code, "label": label}
            for code, label in matrix["actions"].items()
        ],
        "task_types": [
            {"code": code, "label": label}
            for code, label in matrix["task_types"].items()
        ],
    }
