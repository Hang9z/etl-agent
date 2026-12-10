"""SeaTunnel 2.3.8 HOCON 编译器、DAG 拓扑构造器、字段 Diff 与 SHA256 指纹工具。"""

import hashlib
import json
from typing import Any

from app.assets.models import (
    DataConnection,
    MetadataProfile,
    SensitivityLevel,
    SourceType,
)
from app.studio.contracts import (
    DagEdge,
    DagNode,
    EtlPlan,
    FieldDiffItem,
    WriteMode,
)

_SENSITIVITY_ORDER = {
    SensitivityLevel.L1_PUBLIC: 1,
    SensitivityLevel.L2_INTERNAL: 2,
    SensitivityLevel.L3_CONFIDENTIAL: 3,
    SensitivityLevel.L4_RESTRICTED: 4,
}


def compute_max_sensitivity(plan: EtlPlan) -> SensitivityLevel:
    """计算 EtlPlan 中映射字段的最高敏感度等级。"""
    highest = SensitivityLevel.L1_PUBLIC
    for fm in plan.field_mappings:
        if _SENSITIVITY_ORDER[fm.sensitivity_level] > _SENSITIVITY_ORDER[highest]:
            highest = fm.sensitivity_level
    return highest


def build_dag(plan: EtlPlan) -> tuple[list[DagNode], list[DagEdge]]:
    """根据 EtlPlan 生成前端可视化 DAG 节点与有向边。"""
    nodes: list[DagNode] = []
    edges: list[DagEdge] = []

    transform_id = "transform_sql"
    for idx, tbl in enumerate(plan.source_tables):
        node_id = f"src_{idx}_{tbl.replace('.', '_')}"
        nodes.append(
            DagNode(
                id=node_id,
                node_type="source",
                label=f"源表: {tbl}",
                table_name=tbl,
            )
        )
        edges.append(DagEdge(source=node_id, target=transform_id, label="extract"))

    nodes.append(
        DagNode(
            id=transform_id,
            node_type="transform",
            label="字段映射与脱敏转换",
            table_name="",
        )
    )

    quality_id = "quality_contract_router"
    nodes.append(
        DagNode(
            id=quality_id,
            node_type="quality_gate",
            label=f"质量契约分流 ({len(plan.quality_contract.rules)} 条规则)",
            table_name="",
        )
    )
    edges.append(DagEdge(source=transform_id, target=quality_id, label="validate"))

    sink_table = (
        plan.shadow_table
        if plan.write_mode == WriteMode.SHADOW_SWAP
        else plan.target_table
    )
    sink_id = "sink_target"
    nodes.append(
        DagNode(
            id=sink_id,
            node_type="sink",
            label=(
                f"影子表写入: {sink_table}"
                if plan.write_mode == WriteMode.SHADOW_SWAP
                else f"目标表写入: {sink_table}"
            ),
            table_name=sink_table,
        )
    )
    edges.append(DagEdge(source=quality_id, target=sink_id, label="valid_rows"))

    err_id = "sink_error"
    nodes.append(
        DagNode(
            id=err_id,
            node_type="error_sink",
            label=f"异常分流表: {plan.quality_contract.error_table}",
            table_name=plan.quality_contract.error_table,
        )
    )
    edges.append(DagEdge(source=quality_id, target=err_id, label="rejected_rows"))

    return nodes, edges


def build_field_diff(
    plan: EtlPlan,
    source_profiles: list[MetadataProfile],
    target_profile: MetadataProfile | None,
) -> list[FieldDiffItem]:
    """生成源端到目标端的字段映射及脱敏前后对比。"""
    src_col_index: dict[tuple[str, str], dict[str, Any]] = {}
    short_col_index: dict[tuple[str, str], dict[str, Any]] = {}
    for prof in source_profiles:
        short_tbl = prof.asset_name.split(".")[-1]
        for col in prof.schema_json:
            col_key = str(col["name"]).lower()
            src_col_index[(prof.asset_name, col_key)] = col
            short_col_index[(short_tbl, col_key)] = col

    tgt_col_index: dict[str, dict[str, Any]] = {}
    if target_profile is not None:
        for col in target_profile.schema_json:
            tgt_col_index[str(col["name"]).lower()] = col

    diffs: list[FieldDiffItem] = []
    for fm in plan.field_mappings:
        col_lower = fm.source_column.lower()
        src_meta = src_col_index.get(
            (fm.source_table, col_lower)
        ) or short_col_index.get((fm.source_table.split(".")[-1], col_lower), {})
        tgt_meta = tgt_col_index.get(fm.target_column.lower(), {})

        src_type = str(src_meta.get("data_type") or fm.source_type)
        tgt_type = str(tgt_meta.get("data_type") or fm.target_type)
        level = SensitivityLevel(
            src_meta.get("sensitivity_level") or fm.sensitivity_level
        )
        pii_tag = src_meta.get("pii_tag")

        if level in (SensitivityLevel.L3_CONFIDENTIAL, SensitivityLevel.L4_RESTRICTED):
            masking_before = f"敏感原文 ({pii_tag or level.value})"
            if fm.masking_rule:
                masking_after = f"已脱敏 ({fm.masking_rule})"
            elif fm.transform_expr and any(
                kw in fm.transform_expr.lower()
                for kw in ("mask", "concat", "sha256", "md5", "substr", "redact", "null")
            ):
                masking_after = f"SQL 表达式脱敏 ({fm.transform_expr})"
            else:
                masking_after = "未脱敏直出 (风险)"
        else:
            masking_before = "普通字段"
            masking_after = fm.masking_rule or "原样映射"

        diffs.append(
            FieldDiffItem(
                source_table=fm.source_table,
                source_column=fm.source_column,
                source_type=src_type,
                target_column=fm.target_column,
                target_type=tgt_type,
                sensitivity_level=level,
                masking_before=masking_before,
                masking_after=masking_after,
                transform_expr=fm.transform_expr or fm.source_column,
            )
        )
    return diffs


def compute_artifact_sha256(plan: EtlPlan, hocon_config: str) -> str:
    """对规范化 EtlPlan 与 HOCON 配置计算确定性 SHA-256 摘要。"""
    normalized_hocon = "\n".join(line.rstrip() for line in hocon_config.strip().splitlines())
    canonical_payload = {
        "etl_plan": plan.model_dump(mode="json"),
        "hocon_config": normalized_hocon,
    }
    encoded = json.dumps(
        canonical_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _hocon_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _jdbc_url_for_connection(conn: DataConnection) -> tuple[str, str]:
    cfg = conn.config_json
    st = SourceType(conn.source_type)
    if st == SourceType.SQLITE:
        db_path = str(cfg.get("database") or cfg.get("path") or "local.db")
        return f"jdbc:sqlite:{db_path}", "org.sqlite.JDBC"
    host = str(cfg.get("host") or "127.0.0.1")
    database = str(cfg.get("database") or "")
    if st in (SourceType.MYSQL, SourceType.DORIS):
        port = int(cfg.get("port") or (9030 if st == SourceType.DORIS else 3306))
        return (
            f"jdbc:mysql://{host}:{port}/{database}?useSSL=false&allowPublicKeyRetrieval=true",
            "com.mysql.cj.jdbc.Driver",
        )
    if st == SourceType.POSTGRESQL:
        port = int(cfg.get("port") or 5432)
        return (
            f"jdbc:postgresql://{host}:{port}/{database}",
            "org.postgresql.Driver",
        )
    return f"jdbc:{st.value}://{host}/{database}", "java.sql.Driver"


def _build_transform_sql(plan: EtlPlan) -> str:
    if plan.join_sql.strip():
        return " ".join(plan.join_sql.strip().splitlines())
    select_items: list[str] = []
    for fm in plan.field_mappings:
        expr = fm.transform_expr.strip() or fm.source_column
        if expr.lower() == fm.target_column.lower():
            select_items.append(expr)
        else:
            select_items.append(f"{expr} AS {fm.target_column}")
    base_table = plan.source_tables[0]
    sql = f"SELECT {', '.join(select_items)} FROM {base_table}"
    if plan.filter_sql.strip():
        sql = f"{sql} WHERE {plan.filter_sql.strip()}"
    return sql


class SeaTunnelHoconCompiler:
    """将结构化 EtlPlan 编译为带 Secret 占位符的 SeaTunnel 2.3.8 HOCON 配置。"""

    @classmethod
    def compile(
        cls,
        plan: EtlPlan,
        source_conn: DataConnection,
        target_conn: DataConnection,
    ) -> str:
        src_type = SourceType(source_conn.source_type)
        tgt_type = SourceType(target_conn.source_type)
        src_cfg = source_conn.config_json
        tgt_cfg = target_conn.config_json

        src_secret_ref = (
            f"${{SECRET_REF:conn_{source_conn.id}}}"
            if source_conn.secret_ref
            else ""
        )
        tgt_secret_ref = (
            f"${{SECRET_REF:conn_{target_conn.id}}}"
            if target_conn.secret_ref
            else ""
        )

        # 1. env block
        lines: list[str] = [
            "env {",
            "  execution.parallelism = 1",
            '  job.mode = "BATCH"',
            f"  job.name = {_hocon_quote(plan.name)}",
            "}",
            "",
        ]

        # 2. source block
        lines.append("source {")
        query_sql = _build_transform_sql(plan)
        if src_type in (
            SourceType.CSV,
            SourceType.JSON,
            SourceType.EXCEL,
            SourceType.PARQUET,
        ):
            file_path = str(src_cfg.get("path") or "samples/orders_users_sample.csv")
            lines.extend(
                [
                    "  LocalFile {",
                    f"    path = {_hocon_quote(file_path)}",
                    f"    file_format_type = {_hocon_quote(src_type.value)}",
                    '    result_table_name = "src_dataset"',
                    "  }",
                ]
            )
        else:
            jdbc_url, driver = _jdbc_url_for_connection(source_conn)
            user = str(src_cfg.get("user") or "")
            lines.extend(
                [
                    "  Jdbc {",
                    f"    url = {_hocon_quote(jdbc_url)}",
                    f"    driver = {_hocon_quote(driver)}",
                    f"    user = {_hocon_quote(user)}",
                    f"    password = {_hocon_quote(src_secret_ref)}",
                    f"    query = {_hocon_quote(query_sql)}",
                    '    result_table_name = "src_dataset"',
                    "  }",
                ]
            )
        lines.extend(["}", ""])

        # 3. transform block（记录 SQL 脱敏/映射投影意图）
        projected_cols = ", ".join(
            (
                fm.target_column
                if not fm.transform_expr.strip()
                or fm.transform_expr.strip().lower() == fm.target_column.lower()
                else f"{fm.transform_expr.strip()} AS {fm.target_column}"
            )
            for fm in plan.field_mappings
        )
        lines.extend(
            [
                "transform {",
                "  Sql {",
                '    source_table_name = "src_dataset"',
                '    result_table_name = "transformed_dataset"',
                f"    query = {_hocon_quote(f'SELECT {projected_cols} FROM src_dataset')}",
                "  }",
                "}",
                "",
            ]
        )

        # 4. sink block（shadow_swap 模式严格写入 shadow_table，绝不直写正式表）
        effective_target_table = (
            plan.shadow_table
            if plan.write_mode == WriteMode.SHADOW_SWAP
            else plan.target_table
        )
        lines.append("sink {")
        if tgt_type == SourceType.DORIS:
            host = str(tgt_cfg.get("host") or "127.0.0.1")
            http_port = int(tgt_cfg.get("http_port") or tgt_cfg.get("fe_http_port") or 8030)
            fenodes = str(tgt_cfg.get("fenodes") or f"{host}:{http_port}")
            tgt_db = str(tgt_cfg.get("database") or "dw_target")
            tgt_user = str(tgt_cfg.get("user") or "root")
            table_only = (
                effective_target_table.split(".", 1)[-1]
                if "." in effective_target_table
                else effective_target_table
            )
            lines.extend(
                [
                    "  Doris {",
                    '    source_table_name = "transformed_dataset"',
                    f"    fenodes = {_hocon_quote(fenodes)}",
                    f"    username = {_hocon_quote(tgt_user)}",
                    f"    password = {_hocon_quote(tgt_secret_ref)}",
                    f"    database = {_hocon_quote(tgt_db)}",
                    f"    table = {_hocon_quote(table_only)}",
                    '    sink.enable-2pc = "true"',
                    f"    sink.label-prefix = {_hocon_quote(f'etl_{plan.name}')}",
                    "    doris.config {",
                    '      format = "json"',
                    '      read_json_by_line = "true"',
                    "    }",
                    "  }",
                ]
            )
        else:
            jdbc_url, driver = _jdbc_url_for_connection(target_conn)
            tgt_user = str(tgt_cfg.get("user") or "")
            lines.extend(
                [
                    "  Jdbc {",
                    '    source_table_name = "transformed_dataset"',
                    f"    url = {_hocon_quote(jdbc_url)}",
                    f"    driver = {_hocon_quote(driver)}",
                    f"    user = {_hocon_quote(tgt_user)}",
                    f"    password = {_hocon_quote(tgt_secret_ref)}",
                    f"    database = {_hocon_quote(str(tgt_cfg.get('database') or ''))}",
                    f"    table = {_hocon_quote(effective_target_table)}",
                    "  }",
                ]
            )
        lines.append("}")
        return "\n".join(lines) + "\n"
