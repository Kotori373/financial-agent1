from __future__ import annotations

from pathlib import Path

from bank_agent.decision_engine import DOCUMENT_LABELS
from bank_agent.statement_analyzer import analyze_transactions, parse_csv_transactions


PDF_HEADER = b"%PDF-"
PNG_HEADER = b"\x89PNG\r\n\x1a\n"
JPG_HEADER = b"\xff\xd8\xff"


def _check(name: str, passed: bool, message: str) -> dict:
    return {
        "name": name,
        "status": "passed" if passed else "failed",
        "message": message,
    }


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _verify_extension(file_name: str, content: bytes) -> list[dict]:
    extension = Path(file_name or "").suffix.lower()
    if extension == ".pdf":
        return [_check("文件格式", content.startswith(PDF_HEADER), "PDF 文件头有效" if content.startswith(PDF_HEADER) else "PDF 文件头无效")]
    if extension == ".png":
        return [_check("文件格式", content.startswith(PNG_HEADER), "PNG 文件头有效" if content.startswith(PNG_HEADER) else "PNG 文件头无效")]
    if extension in {".jpg", ".jpeg"}:
        return [_check("文件格式", content.startswith(JPG_HEADER), "JPG 文件头有效" if content.startswith(JPG_HEADER) else "JPG 文件头无效")]
    if extension == ".csv":
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return [_check("CSV 内容", False, "CSV 文件必须使用 UTF-8 文本编码")]

        transactions = parse_csv_transactions(text)
        if not transactions:
            return [_check("CSV 内容", False, "CSV 必须包含 date、amount、type 字段并至少有一条交易")]

        summary = analyze_transactions(transactions)
        return [
            _check(
                "CSV 内容",
                True,
                "识别 %s 笔交易，覆盖 %s 个月" % (len(transactions), summary.get("months_count") or 0),
            )
        ]
    return [_check("文件格式", False, "文件类型不在材料核验范围内")]


def verify_document_upload(upload: dict) -> dict:
    path = Path(upload.get("stored_path") or "")
    content = _read_bytes(path) if path else b""
    checks = [
        _check("文件存在", path.is_file(), "文件已保存" if path.is_file() else "未找到已保存文件"),
        _check("文件大小", bool(content), "文件非空" if content else "文件内容为空"),
    ]
    if content:
        checks.extend(_verify_extension(upload.get("file_name") or "", content))

    issues = [item["message"] for item in checks if item["status"] != "passed"]
    status = "failed" if issues else "passed"
    document_code = upload.get("document_code") or ""
    return {
        "document_code": document_code,
        "label": DOCUMENT_LABELS.get(document_code, document_code),
        "file_name": upload.get("file_name") or "",
        "status": status,
        "checks": checks,
        "issues": issues,
        "summary": "核验通过" if status == "passed" else "核验未通过：%s" % "；".join(issues),
    }


def verify_document_uploads(uploads: list[dict]) -> dict:
    items = [verify_document_upload(upload) for upload in uploads]
    failed = [item for item in items if item["status"] != "passed"]
    return {
        "status": "failed" if failed else "passed",
        "passed_count": len(items) - len(failed),
        "failed_count": len(failed),
        "items": items,
    }

