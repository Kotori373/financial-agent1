from __future__ import annotations

import hashlib
import json
import os
import re
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.permission_matrix import validate_permission_matrix


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PERMISSION_MATRIX_VERSION_FILE = ROOT / "data" / "permission_matrix_versions.json"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def get_permission_matrix_version_file() -> Path:
    configured = os.environ.get("BANK_AGENT_PERMISSION_MATRIX_VERSION_FILE")
    return Path(configured) if configured else DEFAULT_PERMISSION_MATRIX_VERSION_FILE


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _read_versions(version_file: Path) -> list[dict]:
    if not version_file.exists():
        return []
    try:
        data = json.loads(version_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_versions(versions: list[dict], version_file: Path) -> None:
    version_file.parent.mkdir(parents=True, exist_ok=True)
    version_file.write_text(json.dumps(versions, ensure_ascii=False, indent=2), encoding="utf-8")


def _canonical_config(config: dict) -> str:
    return json.dumps(config, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _config_hash(config: dict) -> str:
    return hashlib.sha256(_canonical_config(config).encode("utf-8")).hexdigest()


def _version_number(record: dict) -> int:
    try:
        return int(record.get("version_number") or 0)
    except (TypeError, ValueError):
        return 0


def _new_version_id(version_number: int) -> str:
    return "permission-matrix-version-%06d" % version_number


def _latest_full_version(versions: list[dict]) -> Optional[dict]:
    if not versions:
        return None
    return sorted(versions, key=lambda item: (_version_number(item), item.get("created_at") or "", item.get("id") or ""))[-1]


def _diff_values(before, after, prefix: str = "") -> list[dict]:
    if isinstance(before, dict) and isinstance(after, dict):
        changes: list[dict] = []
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


def summarize_permission_matrix_version(record: dict) -> dict:
    return {
        "id": record.get("id") or "",
        "version_number": _version_number(record),
        "created_at": record.get("created_at") or "",
        "operator": record.get("operator") or "",
        "summary": record.get("summary") or "",
        "config_hash": record.get("config_hash") or "",
        "changed_count": len(record.get("change_summary") or []),
        "change_summary": deepcopy(record.get("change_summary") or []),
    }


def create_permission_matrix_version(
    config: dict,
    operator: str = "system",
    summary: str = "",
    previous_config: Optional[dict] = None,
    version_file: Optional[Path] = None,
    created_at: str = "",
) -> dict:
    validated = deepcopy(validate_permission_matrix(config))
    version_file = Path(version_file) if version_file else get_permission_matrix_version_file()
    versions = _read_versions(version_file)
    latest = _latest_full_version(versions)
    version_number = _version_number(latest or {}) + 1
    if previous_config is None and latest:
        previous_config = latest.get("config_snapshot") or {}

    record = {
        "id": _new_version_id(version_number),
        "version_number": version_number,
        "created_at": created_at or _now_text(),
        "operator": operator or "system",
        "summary": summary or "权限矩阵更新",
        "config_hash": _config_hash(validated),
        "change_summary": _diff_values(validate_permission_matrix(previous_config or validated), validated),
        "config_snapshot": validated,
    }
    versions.append(record)
    _write_versions(versions, version_file)
    return record


def ensure_permission_matrix_version_for_config(
    config: dict,
    operator: str = "system",
    summary: str = "当前权限矩阵基线",
    version_file: Optional[Path] = None,
    created_at: str = "",
) -> dict:
    validated = deepcopy(validate_permission_matrix(config))
    version_file = Path(version_file) if version_file else get_permission_matrix_version_file()
    versions = _read_versions(version_file)
    latest = _latest_full_version(versions)
    current_hash = _config_hash(validated)
    if latest and latest.get("config_hash") == current_hash:
        return latest
    return create_permission_matrix_version(
        validated,
        operator=operator,
        summary=summary,
        previous_config=(latest or {}).get("config_snapshot") if latest else validated,
        version_file=version_file,
        created_at=created_at,
    )


def list_permission_matrix_versions(
    limit: Optional[int] = None,
    version_file: Optional[Path] = None,
) -> list[dict]:
    version_file = Path(version_file) if version_file else get_permission_matrix_version_file()
    versions = sorted(
        _read_versions(version_file),
        key=lambda item: (_version_number(item), item.get("created_at") or "", item.get("id") or ""),
        reverse=True,
    )
    if limit is not None:
        versions = versions[: int(limit)]
    return [summarize_permission_matrix_version(item) for item in versions]


def get_permission_matrix_version(version_id: str, version_file: Optional[Path] = None) -> dict:
    if not SAFE_ID_RE.match(version_id or ""):
        raise ValueError("invalid permission matrix version id")
    version_file = Path(version_file) if version_file else get_permission_matrix_version_file()
    for version in _read_versions(version_file):
        if version.get("id") == version_id:
            return version
    raise FileNotFoundError("permission matrix version not found")
