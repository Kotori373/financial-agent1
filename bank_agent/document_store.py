from __future__ import annotations

import base64
import binascii
import json
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.db import get_database_file, is_database_file, migrate_json_records_once, read_json_records, write_json_records


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DOCUMENT_DIR = ROOT / "data" / "documents"
DEFAULT_DOCUMENT_INDEX = ROOT / "data" / "document_uploads.json"
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".csv"}
MAX_DOCUMENT_BYTES = 5 * 1024 * 1024


def get_document_dir() -> Path:
    configured = os.environ.get("BANK_AGENT_DOCUMENT_DIR")
    return Path(configured) if configured else DEFAULT_DOCUMENT_DIR


def get_document_index_file() -> Path:
    configured = os.environ.get("BANK_AGENT_DOCUMENT_INDEX_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _safe_id(value: str, field: str) -> str:
    if not SAFE_ID_RE.match(value or ""):
        raise ValueError("%s is invalid" % field)
    return value


def _safe_file_name(file_name: str) -> str:
    name = Path(file_name or "").name.strip()
    if not name:
        raise ValueError("file_name is required")
    name = SAFE_FILENAME_RE.sub("_", name)
    extension = Path(name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("unsupported document file type")
    return name


def _decode_content(content_base64: str) -> bytes:
    if not isinstance(content_base64, str) or not content_base64:
        raise ValueError("content_base64 is required")
    try:
        content = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("content_base64 is invalid")
    if not content:
        raise ValueError("document content cannot be empty")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("document content is too large")
    return content


def _read_uploads(index_file: Path) -> list[dict]:
    if is_database_file(index_file):
        if Path(index_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("document_uploads", DEFAULT_DOCUMENT_INDEX, index_file, "id")
        return read_json_records("document_uploads", index_file)
    if not index_file.exists():
        return []
    try:
        data = json.loads(index_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_uploads(uploads: list[dict], index_file: Path) -> None:
    if is_database_file(index_file):
        write_json_records("document_uploads", uploads, index_file, "id")
        return
    index_file.parent.mkdir(parents=True, exist_ok=True)
    index_file.write_text(json.dumps(uploads, ensure_ascii=False, indent=2), encoding="utf-8")


def save_document_upload(
    report_id: str,
    task_id: str,
    document_code: str,
    file_name: str,
    content_type: str,
    content_base64: str,
    document_dir: Optional[Path] = None,
    index_file: Optional[Path] = None,
) -> dict:
    report_id = _safe_id(report_id, "report_id")
    task_id = _safe_id(task_id, "task_id")
    document_code = _safe_id(document_code, "document_code")
    safe_name = _safe_file_name(file_name)
    content = _decode_content(content_base64)
    document_dir = Path(document_dir) if document_dir else get_document_dir()
    index_file = Path(index_file) if index_file else get_document_index_file()

    upload_id = "doc-%s" % uuid.uuid4().hex[:12]
    report_dir = document_dir / report_id
    report_dir.mkdir(parents=True, exist_ok=True)
    stored_name = "%s_%s_%s" % (upload_id, document_code, safe_name)
    stored_path = (report_dir / stored_name).resolve()
    root = report_dir.resolve()
    if root not in stored_path.parents:
        raise ValueError("invalid document path")
    stored_path.write_bytes(content)

    record = {
        "id": upload_id,
        "report_id": report_id,
        "task_id": task_id,
        "document_code": document_code,
        "file_name": safe_name,
        "content_type": content_type or "application/octet-stream",
        "size_bytes": len(content),
        "stored_path": str(stored_path),
        "created_at": _now_text(),
    }
    uploads = _read_uploads(index_file)
    uploads.append(record)
    _write_uploads(uploads, index_file)
    return record


def list_document_uploads(
    report_id: Optional[str] = None,
    task_id: Optional[str] = None,
    index_file: Optional[Path] = None,
) -> list[dict]:
    index_file = Path(index_file) if index_file else get_document_index_file()
    uploads = _read_uploads(index_file)
    if report_id:
        uploads = [item for item in uploads if item.get("report_id") == report_id]
    if task_id:
        uploads = [item for item in uploads if item.get("task_id") == task_id]
    return sorted(uploads, key=lambda item: item.get("created_at") or "", reverse=True)
