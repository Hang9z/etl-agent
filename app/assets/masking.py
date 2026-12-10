"""敏感字段自动识别、分级与采样数据零明文脱敏引擎。"""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.assets.models import SensitivityLevel

_PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
_ID_CARD_RE = re.compile(r"^\d{17}[\dXx]$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_BANK_CARD_RE = re.compile(r"^\d{16,19}$")


def classify_column_sensitivity(
    col_name: str, samples: list[Any]
) -> tuple[SensitivityLevel, str | None]:
    """结合列名关键词与样本正则，判定字段敏感级别与 PII 标签。"""
    lowered = col_name.lower()

    if any(k in lowered for k in ("password", "passwd", "secret", "token", "api_key")):
        return SensitivityLevel.L4_RESTRICTED, "secret"
    if any(k in lowered for k in ("id_card", "idcard", "identity", "ssn", "passport")):
        return SensitivityLevel.L4_RESTRICTED, "id_card"
    if any(k in lowered for k in ("bank_card", "card_no", "account_no")):
        return SensitivityLevel.L4_RESTRICTED, "bank_card"
    if any(k in lowered for k in ("phone", "mobile", "tel")):
        return SensitivityLevel.L3_CONFIDENTIAL, "phone"
    if "email" in lowered or "mail" in lowered:
        return SensitivityLevel.L3_CONFIDENTIAL, "email"
    if any(k in lowered for k in ("address", "salary", "income")):
        return SensitivityLevel.L3_CONFIDENTIAL, "address"
    if any(k in lowered for k in ("amount", "price", "cost", "revenue")):
        return SensitivityLevel.L2_INTERNAL, None

    # 样本值内容补充探测（列名不规范时兜底拦截）
    for raw in samples:
        if raw is None:
            continue
        text = str(raw).strip()
        if not text:
            continue
        if _ID_CARD_RE.match(text):
            return SensitivityLevel.L4_RESTRICTED, "id_card"
        if _PHONE_RE.match(text):
            return SensitivityLevel.L3_CONFIDENTIAL, "phone"
        if _EMAIL_RE.match(text):
            return SensitivityLevel.L3_CONFIDENTIAL, "email"
        if _BANK_CARD_RE.match(text):
            return SensitivityLevel.L4_RESTRICTED, "bank_card"

    return SensitivityLevel.L1_PUBLIC, None


def _to_json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, float) and value != value:  # NaN
        return None
    return value


def mask_value(value: Any, pii_tag: str | None) -> Any:
    """对单格敏感值执行不可逆掩码，保证零明文输出。"""
    safe = _to_json_safe(value)
    if safe is None or pii_tag is None:
        return safe

    text = str(safe).strip()
    if not text:
        return safe

    if pii_tag == "secret":
        return "[REDACTED]"
    if pii_tag == "phone":
        if len(text) >= 7:
            return f"{text[:3]}****{text[-4:]}"
        return "***"
    if pii_tag == "id_card":
        if len(text) >= 8:
            return f"{text[:4]}{'*' * (len(text) - 8)}{text[-4:]}"
        return "****"
    if pii_tag == "bank_card":
        if len(text) >= 4:
            return f"****{text[-4:]}"
        return "****"
    if pii_tag == "email":
        if "@" in text:
            local, domain = text.split("@", 1)
            prefix = local[0] if local else "*"
            return f"{prefix}***@{domain}"
        return "***"
    if pii_tag == "address":
        if len(text) > 4:
            return f"{text[:2]}****{text[-2:]}"
        return "****"
    return safe


def mask_sample_rows(
    rows: list[dict[str, Any]], col_tags: dict[str, str | None]
) -> list[dict[str, Any]]:
    """对整批采样行执行列级脱敏。"""
    masked_rows: list[dict[str, Any]] = []
    for row in rows:
        masked_rows.append(
            {col: mask_value(val, col_tags.get(col)) for col, val in row.items()}
        )
    return masked_rows
