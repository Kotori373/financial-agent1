from __future__ import annotations

import json
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Optional

from bank_agent.db import get_database_file, is_database_file, migrate_json_records_once, read_json_records, write_json_records
from bank_agent.user_directory import get_user


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SESSION_FILE = ROOT / "data" / "sessions.json"


def get_session_file() -> Path:
    configured = os.environ.get("BANK_AGENT_SESSION_FILE")
    return Path(configured) if configured else get_database_file()


def _now_text() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _read_sessions(session_file: Path) -> list[dict]:
    if is_database_file(session_file):
        if Path(session_file).resolve() == get_database_file().resolve():
            migrate_json_records_once("sessions", DEFAULT_SESSION_FILE, session_file, "session_token")
        return read_json_records("sessions", session_file)
    if not session_file.exists():
        return []
    try:
        data = json.loads(session_file.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write_sessions(sessions: list[dict], session_file: Path) -> None:
    if is_database_file(session_file):
        write_json_records("sessions", sessions, session_file, "session_token")
        return
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_text(json.dumps(sessions, ensure_ascii=False, indent=2), encoding="utf-8")


def create_session(user_id: str, session_file: Optional[Path] = None) -> dict:
    user = get_user(user_id)
    session_file = Path(session_file) if session_file else get_session_file()
    sessions = _read_sessions(session_file)
    token = "session-%s" % secrets.token_urlsafe(24)
    record = {
        "session_token": token,
        "user_id": user["id"],
        "created_at": _now_text(),
    }
    sessions.append(record)
    _write_sessions(sessions, session_file)
    return {
        "session_token": token,
        "user": user,
        "created_at": record["created_at"],
    }


def get_session_user(session_token: Optional[str], session_file: Optional[Path] = None) -> dict:
    token = str(session_token or "").strip()
    if not token:
        raise PermissionError("session token is required")
    session_file = Path(session_file) if session_file else get_session_file()
    for session in _read_sessions(session_file):
        if session.get("session_token") == token:
            return get_user(session.get("user_id"))
    raise PermissionError("session token is invalid")
