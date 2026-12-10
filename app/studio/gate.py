"""确定性静态门禁（HOCON 语法、防凭据泄露、SQL 只读、Schema 对齐、主键去重、PII 脱敏与影子表隔离）。"""

import re
from typing import Any

import sqlglot
from pyhocon import ConfigFactory
from sqlglot import exp

from app.assets.models import MetadataProfile, SensitivityLevel
from app.studio.contracts import (
    DedupStrategy,
    EtlPlan,
    GateCheckItem,
    GateReport,
    SyncMode,
    WriteMode,
)

_SECRET_PLACEHOLDER_RE = re.compile(r"^\$\{SECRET_REF:conn_\d+\}$")
_PLAINTEXT_SECRET_LINE_RE = re.compile(
    r"""(?im)^\s*(?:password|passwd|secret|token|api_key)\s*=\s*"([^"]*)"\s*$"""
)
_PII_MASKING_HINTS = (
    "mask",
    "phone_mask",
    "id_card_mask",
    "email_mask",
    "hash",
    "sha256",
    "md5",
    "redact",
    "drop",
    "concat",
    "substr",
    "regexp_replace",
)

_FORBIDDEN_SQL_NODES = (
    exp.Drop,
    exp.Delete,
    exp.Update,
    exp.Insert,
    exp.Alter,
    exp.Create,
    exp.Command,
)


def _coarse_type(raw_type: str) -> str:
    lowered = raw_type.lower().split("(")[0].strip()
    if any(k in lowered for k in ("int", "tinyint", "smallint", "bigint", "serial")):
        return "int"
    if any(k in lowered for k in ("decimal", "numeric", "float", "double", "real")):
        return "number"
    if any(k in lowered for k in ("bool",)):
        return "bool"
    if any(k in lowered for k in ("date", "time", "timestamp")):
        return "datetime"
    return "string"


def _types_compatible(src_type: str, tgt_type: str) -> bool:
    c_src = _coarse_type(src_type)
    c_tgt = _coarse_type(tgt_type)
    if c_src == c_tgt or c_tgt == "string":
        return True
    if {c_src, c_tgt} <= {"int", "number"}:
        return True
    return False


def _extract_sink_table(parsed_hocon: Any) -> str | None:
    sink = parsed_hocon.get("sink", None)
    if not isinstance(sink, dict):
        return None
    for plugin_cfg in sink.values():
        if isinstance(plugin_cfg, dict) and "table" in plugin_cfg:
            return str(plugin_cfg["table"])
    return None


def _sqlglot_dialect(source_type: str) -> str:
    mapping = {
        "mysql": "mysql",
        "doris": "mysql",
        "postgresql": "postgres",
        "sqlite": "sqlite",
    }
    return mapping.get(source_type.lower(), "mysql")


def _resolve_table_cols(
    table_name: str, src_cols_by_table: dict[str, dict[str, dict[str, Any]]]
) -> dict[str, dict[str, Any]] | None:
    if table_name in src_cols_by_table:
        return src_cols_by_table[table_name]
    short = table_name.split(".")[-1]
    for asset_name, cols in src_cols_by_table.items():
        if asset_name.split(".")[-1] == short:
            return cols
    return None


class DeterministicGate:
    """对生成的 EtlPlan 与 HOCON 执行全量确定性静态校验。"""

    @classmethod
    def validate(
        cls,
        plan: EtlPlan,
        hocon_config: str,
        *,
        source_profiles: list[MetadataProfile],
        target_profile: MetadataProfile | None,
        source_type: str = "mysql",
    ) -> GateReport:
        checks: list[GateCheckItem] = []
        parsed_hocon: Any = None

        # 1. HOCON 语法与顶层节校验
        try:
            parsed_hocon = ConfigFactory.parse_string(hocon_config, resolve=False)
            missing_sections = [
                sec
                for sec in ("env", "source", "sink")
                if not isinstance(parsed_hocon.get(sec, None), dict)
                or len(parsed_hocon.get(sec)) == 0
            ]
            if missing_sections:
                checks.append(
                    GateCheckItem(
                        rule_code="HOCON_SYNTAX",
                        passed=False,
                        message=f"HOCON 缺少必要配置节或配置节为空: {missing_sections}",
                        auto_fixable=True,
                    )
                )
            else:
                checks.append(
                    GateCheckItem(
                        rule_code="HOCON_SYNTAX",
                        passed=True,
                        message="SeaTunnel HOCON 语法与 env/source/sink 结构合法",
                    )
                )
        except Exception as exc:
            checks.append(
                GateCheckItem(
                    rule_code="HOCON_SYNTAX",
                    passed=False,
                    message=f"pyhocon 解析失败: {type(exc).__name__}: {exc}",
                    auto_fixable=True,
                )
            )

        # 2. 凭据零明文防泄露校验
        leaked_lines: list[str] = []
        for match in _PLAINTEXT_SECRET_LINE_RE.finditer(hocon_config):
            val = match.group(1).strip()
            if val and not _SECRET_PLACEHOLDER_RE.match(val):
                leaked_lines.append(match.group(0).strip())
        if leaked_lines:
            checks.append(
                GateCheckItem(
                    rule_code="SECRET_LEAK_GUARD",
                    passed=False,
                    message=(
                        "检测到非占位符明文凭据，违反零明文安全策略: "
                        + "; ".join(leaked_lines)
                    ),
                    auto_fixable=False,
                )
            )
        else:
            checks.append(
                GateCheckItem(
                    rule_code="SECRET_LEAK_GUARD",
                    passed=True,
                    message="未检测到明文密码或 Secret 泄露（全部使用 ${SECRET_REF:...} 占位）",
                )
            )

        # 3. SQL 语法与只读安全校验
        dialect = _sqlglot_dialect(source_type)
        sql_candidates = [
            ("join_sql", plan.join_sql.strip()),
        ]
        sql_passed = True
        sql_msgs: list[str] = []
        for label, sql_text in sql_candidates:
            if not sql_text:
                continue
            try:
                expressions = [
                    e for e in sqlglot.parse(sql_text, read=dialect) if e is not None
                ]
                if len(expressions) != 1:
                    sql_passed = False
                    sql_msgs.append(f"{label} 只能包含单条 SELECT 语句（当前 {len(expressions)} 条）")
                    continue
                root = expressions[0]
                has_forbidden = isinstance(root, _FORBIDDEN_SQL_NODES) or any(
                    root.find(node_cls) is not None for node_cls in _FORBIDDEN_SQL_NODES
                )
                if has_forbidden or not isinstance(root, exp.Query):
                    sql_passed = False
                    sql_msgs.append(f"{label} 包含非只读 DDL/DML 操作，已拦截")
            except Exception as exc:
                sql_passed = False
                sql_msgs.append(f"{label} SQL 语法解析失败: {exc}")

        checks.append(
            GateCheckItem(
                rule_code="SQL_SYNTAX_AND_READONLY",
                passed=sql_passed,
                message=(
                    "SQL 语法校验通过且为严格只读查询"
                    if sql_passed
                    else "; ".join(sql_msgs)
                ),
                auto_fixable=False,
            )
        )

        # 4. Schema 字段存在性与类型兼容性校验
        src_cols_by_table: dict[str, dict[str, dict[str, Any]]] = {}
        for prof in source_profiles:
            src_cols_by_table[prof.asset_name] = {
                str(col["name"]).lower(): col for col in prof.schema_json
            }

        tgt_cols: dict[str, dict[str, Any]] = {}
        if target_profile is not None:
            tgt_cols = {
                str(col["name"]).lower(): col for col in target_profile.schema_json
            }

        type_guarded_cols = {
            r.column.lower()
            for r in plan.quality_contract.rules
            if r.rule_type.lower()
            in {
                "type_cast",
                "int",
                "integer",
                "bigint",
                "datetime",
                "timestamp",
                "date",
                "decimal",
                "float",
                "number",
                "numeric",
            }
        }
        schema_errors: list[str] = []
        if source_profiles:
            for fm in plan.field_mappings:
                table_cols = _resolve_table_cols(fm.source_table, src_cols_by_table)
                if table_cols is None:
                    schema_errors.append(f"源表 {fm.source_table} 不在已探查 Profile 中")
                elif fm.source_column.lower() not in table_cols:
                    schema_errors.append(
                        f"源字段 {fm.source_table}.{fm.source_column} 不存在"
                    )
                else:
                    real_src_type = str(table_cols[fm.source_column.lower()]["data_type"])
                    if tgt_cols and fm.target_column.lower() in tgt_cols:
                        real_tgt_type = str(
                            tgt_cols[fm.target_column.lower()]["data_type"]
                        )
                        has_cast_guard = (
                            fm.target_column.lower() in type_guarded_cols
                            or fm.source_column.lower() in type_guarded_cols
                            or any(
                                kw in (fm.transform_expr or "").upper()
                                for kw in ("CAST(", "CONVERT(", "STR_TO_DATE(", "TO_DATE(")
                            )
                        )
                        if not _types_compatible(real_src_type, real_tgt_type) and not has_cast_guard:
                            schema_errors.append(
                                f"字段 {fm.source_column}->{fm.target_column} 类型不兼容 "
                                f"({real_src_type} vs {real_tgt_type})"
                            )

        if tgt_cols:
            for fm in plan.field_mappings:
                if fm.target_column.lower() not in tgt_cols:
                    schema_errors.append(f"目标字段 {fm.target_column} 不在目标表 Schema 中")

        checks.append(
            GateCheckItem(
                rule_code="SCHEMA_ALIGNMENT",
                passed=len(schema_errors) == 0,
                message=(
                    "源/目标 Schema 字段与数据类型对齐通过"
                    if not schema_errors
                    else "; ".join(schema_errors)
                ),
                auto_fixable=False,
            )
        )

        # 5. 主键去重与增量水位线校验
        pk_errors: list[str] = []
        mapped_targets = {fm.target_column.lower() for fm in plan.field_mappings}
        if plan.sync_mode == SyncMode.INCREMENTAL or plan.write_mode in (
            WriteMode.UPSERT,
            WriteMode.SHADOW_SWAP,
        ):
            if not plan.primary_keys:
                pk_errors.append("增量同步或宽表写入必须声明 primary_keys 主键字段")
            else:
                for pk in plan.primary_keys:
                    if pk.lower() not in mapped_targets:
                        pk_errors.append(f"主键 {pk} 未包含在目标字段映射中")
            if plan.dedup_strategy == DedupStrategy.NONE:
                pk_errors.append("dedup_strategy 不能为 none，必须启用主键去重策略")
        if plan.sync_mode == SyncMode.INCREMENTAL and not (
            plan.watermark_column and plan.watermark_column.strip()
        ):
            pk_errors.append("增量同步必须指定 watermark_column 水位线字段")

        checks.append(
            GateCheckItem(
                rule_code="PRIMARY_KEY_DEDUP",
                passed=len(pk_errors) == 0,
                message=(
                    f"主键去重 ({plan.primary_keys}, {plan.dedup_strategy.value}) 与水位线校验通过"
                    if not pk_errors
                    else "; ".join(pk_errors)
                ),
                auto_fixable=bool(plan.primary_keys and plan.dedup_strategy == DedupStrategy.NONE),
            )
        )

        # 6. L3/L4 敏感 PII 字段脱敏防泄露校验
        pii_errors: list[str] = []
        for fm in plan.field_mappings:
            effective_level = fm.sensitivity_level
            table_cols = _resolve_table_cols(fm.source_table, src_cols_by_table)
            if table_cols is not None:
                col_meta = table_cols.get(fm.source_column.lower())
                if col_meta:
                    effective_level = SensitivityLevel(col_meta["sensitivity_level"])
            if effective_level in (
                SensitivityLevel.L3_CONFIDENTIAL,
                SensitivityLevel.L4_RESTRICTED,
            ):
                rule_ok = bool(
                    fm.masking_rule
                    and any(h in fm.masking_rule.lower() for h in _PII_MASKING_HINTS)
                )
                expr_ok = bool(
                    fm.transform_expr
                    and any(h in fm.transform_expr.lower() for h in _PII_MASKING_HINTS)
                )
                if not (rule_ok or expr_ok):
                    pii_errors.append(
                        f"高敏字段 {fm.source_table}.{fm.source_column} ({effective_level.value}) "
                        "未配置脱敏规则 (masking_rule 或 SQL 脱敏表达式)"
                    )

        checks.append(
            GateCheckItem(
                rule_code="PII_PROTECTION",
                passed=len(pii_errors) == 0,
                message=(
                    "所有 L3/L4 敏感字段均已配置脱敏或匿名化转换规则"
                    if not pii_errors
                    else "; ".join(pii_errors)
                ),
                auto_fixable=len(pii_errors) > 0,
            )
        )

        # 7. 质量契约与运行监督预算校验
        qc_errors: list[str] = []
        if not plan.quality_contract.error_table.strip():
            qc_errors.append("QualityContract 缺少 error_table 异常分流表")
        if not (0.0 < plan.quality_contract.max_reject_ratio <= 0.5):
            qc_errors.append("max_reject_ratio 必须在 (0, 0.5] 区间内")
        sup = plan.supervision_contract
        if (
            sup.max_read_rows <= 0
            or sup.max_write_bytes <= 0
            or sup.max_duration_seconds <= 0
        ):
            qc_errors.append("RuntimeSupervisionContract 执行预算配额必须大于 0")

        checks.append(
            GateCheckItem(
                rule_code="QUALITY_AND_SUPERVISION_CONTRACT",
                passed=len(qc_errors) == 0,
                message=(
                    "质量契约与运行时监督预算配额完整合法"
                    if not qc_errors
                    else "; ".join(qc_errors)
                ),
                auto_fixable=False,
            )
        )

        # 8. 影子表原子发布隔离校验
        shadow_errors: list[str] = []
        if plan.write_mode == WriteMode.SHADOW_SWAP:
            if plan.shadow_table.strip() == plan.target_table.strip():
                shadow_errors.append("shadow_swap 模式下 shadow_table 不能与 target_table 同名")
            if parsed_hocon is not None:
                sink_table = _extract_sink_table(parsed_hocon)
                expected_short = plan.shadow_table.split(".")[-1]
                if sink_table is None:
                    shadow_errors.append("HOCON sink 未配置目标写入表 table")
                elif sink_table.split(".")[-1] != expected_short:
                    shadow_errors.append(
                        f"HOCON sink.table={sink_table} 必须写入影子表 {plan.shadow_table}，禁止直写正式表"
                    )

        checks.append(
            GateCheckItem(
                rule_code="SHADOW_TABLE_ISOLATION",
                passed=len(shadow_errors) == 0,
                message=(
                    f"影子表写入隔离校验通过 (sink -> {plan.shadow_table})"
                    if not shadow_errors
                    else "; ".join(shadow_errors)
                ),
                auto_fixable=bool(plan.write_mode == WriteMode.SHADOW_SWAP),
            )
        )

        error_count = sum(1 for item in checks if not item.passed and item.severity == "error")
        warning_count = sum(
            1 for item in checks if not item.passed and item.severity != "error"
        )
        return GateReport(
            passed=error_count == 0,
            checks=checks,
            error_count=error_count,
            warning_count=warning_count,
        )
