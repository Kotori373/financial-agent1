from __future__ import annotations

import re
from typing import Any


PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d)(\d{4})(\d{4})(?!\d)")
ID_CARD_RE = re.compile(r"(?<!\d)(\d{3})\d{11}(\d{3}[\dXx])(?!\d)")
BANK_CARD_RE = re.compile(r"(?<!\d)(\d{4})\d{8,12}(\d{4})(?!\d)")
CUSTOMER_TEXT_RE = re.compile(r"(客户(?:姓名)?[:：])([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff·]{1,20})")

NAME_KEYS = {"name", "customer_name", "legal_person_name"}
PHONE_KEYS = {"phone", "mobile", "mobile_phone", "phone_number", "tel", "telephone"}
ID_CARD_KEYS = {"id_card", "id_card_no", "identity_no", "identity_number", "legal_person_id"}
BANK_CARD_KEYS = {"bank_card", "bank_card_no", "bank_account", "account_number", "card_number"}
CUSTOMER_ID_KEYS = {"customer_id", "customer_no", "customer_number", "client_id", "client_no"}


def mask_phone(value: str) -> str:
    text = str(value or "")
    match = PHONE_RE.fullmatch(text)
    if not match:
        return PHONE_RE.sub(lambda item: "%s****%s" % (item.group(1), item.group(3)), text)
    return "%s****%s" % (match.group(1), match.group(3))


def mask_id_card(value: str) -> str:
    text = str(value or "")
    match = ID_CARD_RE.fullmatch(text)
    if not match:
        return ID_CARD_RE.sub(lambda item: "%s***********%s" % (item.group(1), item.group(2)), text)
    return "%s***********%s" % (match.group(1), match.group(2))


def mask_bank_card(value: str) -> str:
    text = str(value or "")
    digits = re.sub(r"\D", "", text)
    if len(digits) < 12:
        return text
    return "%s **** **** %s" % (digits[:4], digits[-4:])


def mask_customer_id(value: str) -> str:
    text = str(value or "")
    if len(text) <= 4:
        return "*" * len(text)
    if len(text) <= 8:
        return "%s****%s" % (text[:1], text[-1:])
    return "%s****%s" % (text[:4], text[-3:])


def mask_name(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) == 1:
        return "*"
    if len(text) == 2:
        return "%s*" % text[0]
    return "%s%s%s" % (text[0], "*" * (len(text) - 2), text[-1])


def _normalized_key(key: str) -> str:
    return str(key or "").strip().lower()


def _mask_by_key(key: str, value: Any):
    normalized = _normalized_key(key)
    if value is None:
        return value
    text = str(value)
    if normalized in NAME_KEYS:
        return mask_name(text)
    if normalized in PHONE_KEYS:
        return mask_phone(text)
    if normalized in ID_CARD_KEYS:
        return mask_id_card(text)
    if normalized in BANK_CARD_KEYS:
        return mask_bank_card(text)
    if normalized in CUSTOMER_ID_KEYS:
        return mask_customer_id(text)
    return sanitize_sensitive_data(value)


def mask_sensitive_text(value: str) -> str:
    text = str(value or "")
    text = PHONE_RE.sub(lambda item: "%s****%s" % (item.group(1), item.group(3)), text)
    text = ID_CARD_RE.sub(lambda item: "%s***********%s" % (item.group(1), item.group(2)), text)
    text = BANK_CARD_RE.sub(lambda item: "%s **** **** %s" % (item.group(1), item.group(2)), text)
    text = CUSTOMER_TEXT_RE.sub(lambda item: "%s%s" % (item.group(1), mask_name(item.group(2))), text)
    return text


def sanitize_sensitive_data(value: Any):
    if isinstance(value, dict):
        return {key: _mask_by_key(str(key), item) for key, item in value.items()}
    if isinstance(value, list):
        return [sanitize_sensitive_data(item) for item in value]
    if isinstance(value, tuple):
        return [sanitize_sensitive_data(item) for item in value]
    if isinstance(value, str):
        return mask_sensitive_text(value)
    return value
