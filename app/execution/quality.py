"""质量契约（QualityContract）字段校验、PII 脱敏与错误表分流引擎（无 eval 安全实现）。"""

import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.assets.masking import mask_value
from app.assets.models import SensitivityLevel
from app.studio.contracts import EtlPlan, FieldMapping, QualityRule

_RANGE_RE = re.compile(
    r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(>=|<=|!=|=|>|<)\s*(-?\d+(?:\.\d+)?)\s*$"
)
_IN_RE = re.compile(
    r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+IN\s*\(([^)]+)\)\s*$", re.IGNORECASE
)
_NOT_NULL_RE = re.compile(
    r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+IS\s+NOT\s+NULL\s*$", re.IGNORECASE
)


class QualityReport(BaseModel):
    """质量契约分流报告。"""

    total_read_rows: int
    valid_rows: int
    rejected_rows: int
    reject_ratio: float
    error_table: str
    error_code_counts: dict[str, int]
    sample_rejected_records: list[dict[str, Any]]


def _json_safe_dict(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, Decimal):
            out[k] = float(v)
        else:
            out[k] = v
    return out


def _parse_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    text = str(val).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _parse_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float, Decimal)):
        num = float(val)
        return None if num != num else num
    text = str(val).strip()
    if not text:
        return None
    try:
        num = float(text)
        return None if num != num else num
    except ValueError:
        return None


def _parse_datetime(val: Any) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val
    text = str(val).strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _check_comparison(val: Any, op: str, threshold_str: str) -> bool:
    num = _parse_float(val)
    if num is None:
        return False
    threshold = float(threshold_str)
    if op == ">":
        return num > threshold
    if op == ">=":
        return num >= threshold
    if op == "<":
        return num < threshold
    if op == "<=":
        return num <= threshold
    if op == "=":
        return num == threshold
    if op == "!=":
        return num != threshold
    return False


def _evaluate_rule(rule: QualityRule, val: Any) -> tuple[bool, str]:
    rtype = rule.rule_type.lower().strip()
    expr = rule.expression.strip()

    if rtype in ("not_null", "notnull"):
        ok = val is not None and str(val).strip() != ""
        return ok, f"字段 {rule.column} 不能为空"

    if rtype in ("type_cast", "int", "integer", "bigint"):
        ok = _parse_int(val) is not None
        return ok, f"字段 {rule.column}={val!r} 无法解析为整数"

    if rtype in ("decimal", "float", "number", "numeric"):
        ok = _parse_float(val) is not None
        return ok, f"字段 {rule.column}={val!r} 无法解析为数值"

    if rtype in ("datetime", "timestamp", "date"):
        ok = _parse_datetime(val) is not None
        return ok, f"字段 {rule.column}={val!r} 不是合法日期时间格式"

    if rtype == "regex":
        if val is None:
            return False, f"字段 {rule.column} 为空，不匹配正则 {expr}"
        ok = re.search(expr, str(val)) is not None
        return ok, f"字段 {rule.column}={val!r} 不匹配正则 {expr}"

    if rtype == "enum":
        m_in = _IN_RE.match(expr)
        raw_items = m_in.group(2) if m_in else expr
        allowed = {item.strip().strip("'\"") for item in raw_items.split(",")}
        ok = val is not None and str(val) in allowed
        return ok, f"字段 {rule.column}={val!r} 不在允许枚举集合 {sorted(allowed)} 内"

    # range / check / custom_sql 安全白名单解析
    if _NOT_NULL_RE.match(expr):
        ok = val is not None and str(val).strip() != ""
        return ok, f"字段 {rule.column} 不满足 IS NOT NULL"

    m_in = _IN_RE.match(expr)
    if m_in:
        allowed = {item.strip().strip("'\"") for item in m_in.group(2).split(",")}
        ok = val is not None and str(val) in allowed
        return ok, f"字段 {rule.column}={val!r} 不在允许集合内"

    m_range = _RANGE_RE.match(expr)
    if m_range:
        _, op, rhs = m_range.groups()
        ok = _check_comparison(val, op, rhs)
        return ok, f"字段 {rule.column}={val!r} 不满足约束 {expr}"

    return True, ""


def _infer_pii_tag(fm: FieldMapping) -> str | None:
    hint = f"{fm.masking_rule or ''} {fm.source_column} {fm.target_column}".lower()
    if "id_card" in hint or "identity" in hint:
        return "id_card"
    if "phone" in hint or "mobile" in hint:
        return "phone"
    if "email" in hint or "mail" in hint:
        return "email"
    if "bank" in hint or "card" in hint:
        return "bank_card"
    if "secret" in hint or "password" in hint:
        return "secret"
    if "address" in hint:
        return "address"
    return None


def _apply_mask_and_coerce(val: Any, fm: FieldMapping) -> tuple[Any, str | None]:
    """根据 FieldMapping 执行类型规范化与不可逆 PII 脱敏。"""
    # 1. 类型兼容性与强类型解析
    tgt_type = fm.target_type.lower().split("(")[0].strip()
    if val is not None:
        if any(k in tgt_type for k in ("bigint", "int", "integer", "smallint", "tinyint")):
            parsed_i = _parse_int(val)
            if parsed_i is None:
                return None, f"目标字段 {fm.target_column} 期望整型，收到非法值 {val!r}"
            val = parsed_i
        elif any(k in tgt_type for k in ("decimal", "numeric", "float", "double", "real")):
            parsed_f = _parse_float(val)
            if parsed_f is None:
                return None, f"目标字段 {fm.target_column} 期望数值型，收到非法值 {val!r}"
            val = parsed_f
        elif any(k in tgt_type for k in ("datetime", "timestamp")):
            parsed_dt = _parse_datetime(val)
            if parsed_dt is None:
                return None, f"目标字段 {fm.target_column} 期望时间型，收到非法值 {val!r}"
            val = parsed_dt.strftime("%Y-%m-%d %H:%M:%S")

    # 2. PII 脱敏执行
    rule = (fm.masking_rule or "").lower()
    is_sensitive = fm.sensitivity_level in (
        SensitivityLevel.L3_CONFIDENTIAL,
        SensitivityLevel.L4_RESTRICTED,
    )
    if val is not None and (rule or is_sensitive):
        if "drop" in rule:
            return None, None
        if "hash" in rule or "sha256" in rule:
            val = hashlib.sha256(str(val).encode("utf-8")).hexdigest()
        else:
            pii_tag = _infer_pii_tag(fm) or (
                "phone" if is_sensitive else None
            )
            if pii_tag:
                val = mask_value(val, pii_tag)

    return val, None


class QualityEvaluator:
    """结合 QualityContract 与目标 Schema 强校验执行有效/错误分流。"""

    @classmethod
    def evaluate_rows(
        cls,
        rows: list[dict[str, Any]],
        plan: EtlPlan,
        *,
        run_id: int,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], QualityReport]:
        valid_rows: list[dict[str, Any]] = []
        rejected_rows: list[dict[str, Any]] = []
        error_code_counts: dict[str, int] = {}
        sample_rejected: list[dict[str, Any]] = []

        # 映射反查表，支持 rule.column 写目标名或源名
        target_to_source = {
            fm.target_column: fm.source_column for fm in plan.field_mappings
        }

        now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")

        for row in rows:
            rejection_code: str | None = None
            rejection_reason: str | None = None

            # Step A: 逐条检验 QualityRule
            for rule in plan.quality_contract.rules:
                if rule.column in row:
                    val = row.get(rule.column)
                else:
                    src_col = target_to_source.get(rule.column, rule.column)
                    val = row.get(src_col)
                ok, reason = _evaluate_rule(rule, val)
                if not ok:
                    rejection_code = rule.error_code
                    rejection_reason = reason
                    break

            # Step B: 目标 Schema 强类型解析 + 脱敏映射
            mapped_row: dict[str, Any] = {}
            if rejection_code is None:
                for fm in plan.field_mappings:
                    raw_val = (
                        row[fm.target_column]
                        if fm.target_column in row
                        else row.get(fm.source_column)
                    )
                    converted, type_err = _apply_mask_and_coerce(raw_val, fm)
                    if type_err is not None:
                        rejection_code = "ERR_TYPE_PARSE"
                        rejection_reason = type_err
                        break
                    mapped_row[fm.target_column] = converted

            if rejection_code is not None:
                error_code_counts[rejection_code] = (
                    error_code_counts.get(rejection_code, 0) + 1
                )
                safe_raw = _json_safe_dict(row)
                err_record = {
                    "run_id": str(run_id),
                    "error_code": rejection_code,
                    "error_reason": (rejection_reason or "质量校验未通过")[:500],
                    "raw_record": json.dumps(safe_raw, ensure_ascii=False),
                    "created_at": now_str,
                }
                rejected_rows.append(err_record)
                if len(sample_rejected) < 10:
                    sample_rejected.append(
                        {
                            "error_code": rejection_code,
                            "error_reason": rejection_reason,
                            "raw_record": safe_raw,
                        }
                    )
            else:
                valid_rows.append(mapped_row)

        total = len(rows)
        rej_count = len(rejected_rows)
        ratio = round(rej_count / total, 4) if total > 0 else 0.0

        report = QualityReport(
            total_read_rows=total,
            valid_rows=len(valid_rows),
            rejected_rows=rej_count,
            reject_ratio=ratio,
            error_table=plan.quality_contract.error_table,
            error_code_counts=error_code_counts,
            sample_rejected_records=sample_rejected,
        )
        return valid_rows, rejected_rows, report
