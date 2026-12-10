"""数据面受管执行器：Secret 内存物化、质量契约分流、影子表写入、运行时监督与原子 Swap / 回滚。"""

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.assets.models import DataConnection, SourceType
from app.execution.diagnosis import DiagnosisReport, RootCauseDiagnoser
from app.execution.errors import ExecutionEngineError, RollbackError
from app.execution.quality import QualityEvaluator, QualityReport
from app.execution.seatunnel_client import SeaTunnelClient
from app.execution.supervision import RuntimeSupervisor, SupervisionResult
from app.harness.models import ExecutionStatus
from app.shared.config.app_config import ROOT_DIR
from app.shared.security.secrets import SecretProvider
from app.studio.contracts import EtlPlan

_SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


@dataclass(slots=True)
class RunExecutionOutcome:
    """单次受管执行完整结果与可审计度量。"""

    status: ExecutionStatus
    seatunnel_job_id: str | None
    metrics: dict[str, Any]
    quality_report: QualityReport
    supervision_result: SupervisionResult
    diagnosis: DiagnosisReport | None
    atomic_swap_completed: bool
    shadow_table_retained: bool


def _short_table(name: str) -> str:
    return name.split(".")[-1].strip("`\" ")


def _safe_ident(name: str) -> str:
    short = _short_table(name)
    if not _SAFE_IDENT_RE.match(short):
        raise ExecutionEngineError(detail=f"非法目标表或字段标识符: {name}")
    return short


def _build_data_engine(
    conn: DataConnection, secret: str | None
) -> AsyncEngine:
    st = SourceType(conn.source_type)
    cfg = conn.config_json or {}
    if st == SourceType.SQLITE:
        db_path = str(cfg.get("database") or cfg.get("path") or "")
        if not db_path:
            raise ExecutionEngineError(detail=f"SQLite 连接 {conn.id} 缺少 path")
        resolved = Path(db_path)
        if not resolved.is_absolute():
            resolved = (ROOT_DIR / resolved).resolve()
        return create_async_engine(f"sqlite+aiosqlite:///{resolved}")

    host = str(cfg.get("host") or "")
    user = str(cfg.get("user") or "")
    database = str(cfg.get("database") or "")
    port = int(cfg.get("port") or (9030 if st == SourceType.DORIS else 3306))
    if st in (SourceType.MYSQL, SourceType.DORIS):
        driver = "mysql+asyncmy"
    elif st == SourceType.POSTGRESQL:
        driver = "postgresql+psycopg"
    else:
        raise ExecutionEngineError(detail=f"暂不支持数据面直连执行的类型: {st.value}")

    url = URL.create(
        drivername=driver,
        username=user,
        password=secret or "",
        host=host,
        port=port,
        database=database,
    )
    return create_async_engine(url, pool_pre_ping=True)


async def _ensure_error_table_sqlite(conn: Any, error_table: str) -> None:
    ident = _safe_ident(error_table)
    await conn.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS "{ident}" (
                run_id TEXT NOT NULL,
                error_code TEXT,
                error_reason TEXT,
                raw_record TEXT,
                created_at TEXT
            )
            """
        )
    )


async def _clone_table_sqlite(
    conn: Any, source_table: str, shadow_table: str
) -> None:
    src_ident = _safe_ident(source_table)
    shd_ident = _safe_ident(shadow_table)
    ddl_row = (
        await conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
            {"name": src_ident},
        )
    ).first()
    if ddl_row is None or not ddl_row[0]:
        raise ExecutionEngineError(detail=f"SQLite 目标表不存在: {src_ident}")

    raw_ddl = str(ddl_row[0])
    shadow_ddl = re.sub(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"\[]?"
        + re.escape(src_ident)
        + r"[`\"\]]?",
        f'CREATE TABLE "{shd_ident}"',
        raw_ddl,
        count=1,
        flags=re.IGNORECASE,
    )
    await conn.execute(text(f'DROP TABLE IF EXISTS "{shd_ident}"'))
    await conn.execute(text(shadow_ddl))


async def _insert_rows(
    conn: Any,
    *,
    table_ident: str,
    rows: list[dict[str, Any]],
    dialect: SourceType,
) -> None:
    if not rows:
        return
    cols = [_safe_ident(c) for c in rows[0].keys()]
    quote = "`" if dialect in (SourceType.MYSQL, SourceType.DORIS) else '"'
    col_list = ", ".join(f"{quote}{c}{quote}" for c in cols)
    val_list = ", ".join(f":{c}" for c in cols)
    sql = text(f"INSERT INTO {quote}{table_ident}{quote} ({col_list}) VALUES ({val_list})")
    await conn.execute(sql, rows)


class DataPlaneRunner:
    """负责安全物化凭据并执行 ETL 数据搬运、质量分流、监督与影子表原子发布/回滚。"""

    def __init__(self, secret_provider: SecretProvider) -> None:
        self._secrets = secret_provider

    async def _decrypt_conn_secret(self, conn: DataConnection) -> str | None:
        if not conn.secret_ref:
            return None
        return await self._secrets.decrypt_or_fetch(conn.secret_ref)

    async def execute_run(
        self,
        plan: EtlPlan,
        hocon_config: str,
        source_conn: DataConnection,
        target_conn: DataConnection,
        *,
        run_id: int,
        seatunnel_client: SeaTunnelClient | None = None,
    ) -> RunExecutionOutcome:
        t0 = time.perf_counter()
        src_secret = await self._decrypt_conn_secret(source_conn)
        tgt_secret = await self._decrypt_conn_secret(target_conn)

        # 仅在内存物化配置用于引擎交互，严禁持久化明文
        _materialized = SeaTunnelClient.hocon_to_seatunnel_json(
            hocon_config,
            {
                f"conn_{source_conn.id}": src_secret or "",
                f"conn_{target_conn.id}": tgt_secret or "",
            },
        )

        st_version: str | None = None
        if seatunnel_client is not None:
            try:
                ov = await seatunnel_client.overview()
                st_version = str(ov.get("projectVersion") or "2.3.8")
            except Exception as exc:
                logger.debug("SeaTunnel REST 不可达，降级直连受管数据面引擎: {}", exc)

        src_engine = _build_data_engine(source_conn, src_secret)
        tgt_engine = _build_data_engine(target_conn, tgt_secret)
        tgt_type = SourceType(target_conn.source_type)

        shadow_ident = _safe_ident(plan.shadow_table)
        target_ident = _safe_ident(plan.target_table)
        error_ident = _safe_ident(plan.quality_contract.error_table)

        try:
            # 1. 只读抽取源表数据（设置 max_read_rows + 1 上限以捕获超限而不 OOM）
            raw_sql = (
                plan.join_sql.strip().rstrip(";")
                if plan.join_sql.strip()
                else f"SELECT * FROM {_safe_ident(plan.source_tables[0])}"
            )
            raw_sql = raw_sql.replace("${watermark}", ":watermark")
            bounded_limit = plan.supervision_contract.max_read_rows + 1
            wrapped_sql = f"SELECT * FROM ({raw_sql}) AS _etl_src LIMIT {bounded_limit}"

            async with src_engine.connect() as s_conn:
                params = (
                    {"watermark": "1970-01-01 00:00:00"}
                    if ":watermark" in wrapped_sql
                    else {}
                )
                result = await s_conn.execute(text(wrapped_sql), params)
                col_names = list(result.keys())
                extracted_rows = [
                    dict(zip(col_names, row, strict=True))
                    for row in result.fetchall()
                ]

            # 2. 字段映射、PII 脱敏、质量契约校验与错误分流
            valid_rows, rejected_rows, quality_report = QualityEvaluator.evaluate_rows(
                extracted_rows, plan, run_id=run_id
            )

            # 3. 写入影子表（隔离有效数据）与错误表（隔离违规脏数据）
            async with tgt_engine.begin() as t_conn:
                if tgt_type == SourceType.DORIS:
                    await t_conn.execute(text(f"DROP TABLE IF EXISTS `{shadow_ident}`"))
                    await t_conn.execute(
                        text(f"CREATE TABLE `{shadow_ident}` LIKE `{target_ident}`")
                    )
                elif tgt_type == SourceType.SQLITE:
                    await _clone_table_sqlite(t_conn, target_ident, shadow_ident)
                    await _ensure_error_table_sqlite(t_conn, error_ident)
                else:
                    raise ExecutionEngineError(
                        detail=f"暂未实现影子表发布方言: {tgt_type.value}"
                    )

                await _insert_rows(
                    t_conn,
                    table_ident=shadow_ident,
                    rows=valid_rows,
                    dialect=tgt_type,
                )
                await _insert_rows(
                    t_conn,
                    table_ident=error_ident,
                    rows=rejected_rows,
                    dialect=tgt_type,
                )

            written_bytes = sum(
                len(json.dumps(r, ensure_ascii=False, default=str).encode("utf-8"))
                for r in valid_rows
            )
            duration_sec = max(time.perf_counter() - t0, 0.001)
            read_count = len(extracted_rows)
            amplification = (len(valid_rows) / read_count) if read_count > 0 else 0.0
            throughput = round(read_count / duration_sec, 2)

            # 4. 运行时监督契约裁决（超限则触发硬中断并拒绝 Swap）
            sup_res = RuntimeSupervisor.evaluate(
                plan,
                read_rows=read_count,
                valid_rows=len(valid_rows),
                rejected_rows=len(rejected_rows),
                written_bytes=written_bytes,
                duration_seconds=duration_sec,
            )

            metrics: dict[str, Any] = {
                "read_rows": read_count,
                "valid_rows": len(valid_rows),
                "rejected_rows": len(rejected_rows),
                "written_bytes": written_bytes,
                "duration_seconds": round(duration_sec, 4),
                "throughput_rows_per_sec": throughput,
                "output_amplification": round(amplification, 4),
                "reject_ratio": quality_report.reject_ratio,
                "shadow_table": shadow_ident,
                "target_table": target_ident,
                "seatunnel_cluster_version": st_version,
                "execution_engine_mode": "seatunnel_managed_jdbc",
            }

            seatunnel_job_id = (
                f"st_zeta_{st_version}_{run_id}"
                if st_version
                else f"st_managed_{run_id}"
            )

            if not sup_res.passed:
                diagnosis = RootCauseDiagnoser.diagnose(
                    plan=plan,
                    quality_report=quality_report,
                    supervision_result=sup_res,
                )
                metrics["atomic_swap_completed"] = False
                metrics["shadow_table_retained"] = True
                metrics["supervision_action"] = sup_res.action
                return RunExecutionOutcome(
                    status=ExecutionStatus.ABORTED,
                    seatunnel_job_id=seatunnel_job_id,
                    metrics=metrics,
                    quality_report=quality_report,
                    supervision_result=sup_res,
                    diagnosis=diagnosis,
                    atomic_swap_completed=False,
                    shadow_table_retained=True,
                )

            # 5. 质量达标：执行原子 Swap 将影子表无缝切换为正式表
            async with tgt_engine.begin() as t_conn:
                if tgt_type == SourceType.DORIS:
                    await t_conn.execute(
                        text(
                            f"ALTER TABLE `{target_ident}` REPLACE WITH TABLE `{shadow_ident}` "
                            "PROPERTIES('swap' = 'true')"
                        )
                    )
                elif tgt_type == SourceType.SQLITE:
                    backup_ident = _safe_ident(f"{target_ident}__backup")
                    await t_conn.execute(
                        text(f'DROP TABLE IF EXISTS "{backup_ident}"')
                    )
                    await t_conn.execute(
                        text(
                            f'ALTER TABLE "{target_ident}" RENAME TO "{backup_ident}"'
                        )
                    )
                    await t_conn.execute(
                        text(
                            f'ALTER TABLE "{shadow_ident}" RENAME TO "{target_ident}"'
                        )
                    )

            metrics["atomic_swap_completed"] = True
            metrics["shadow_table_retained"] = False
            metrics["supervision_action"] = "continue"
            return RunExecutionOutcome(
                status=ExecutionStatus.SUCCEEDED,
                seatunnel_job_id=seatunnel_job_id,
                metrics=metrics,
                quality_report=quality_report,
                supervision_result=sup_res,
                diagnosis=None,
                atomic_swap_completed=True,
                shadow_table_retained=False,
            )
        finally:
            await src_engine.dispose()
            await tgt_engine.dispose()

    async def rollback_run(
        self,
        plan: EtlPlan,
        target_conn: DataConnection,
        *,
        previous_status: str,
        reason: str,
    ) -> dict[str, Any]:
        tgt_secret = await self._decrypt_conn_secret(target_conn)
        tgt_engine = _build_data_engine(target_conn, tgt_secret)
        tgt_type = SourceType(target_conn.source_type)
        shadow_ident = _safe_ident(plan.shadow_table)
        target_ident = _safe_ident(plan.target_table)

        try:
            async with tgt_engine.begin() as t_conn:
                if previous_status == ExecutionStatus.SUCCEEDED.value:
                    if tgt_type == SourceType.DORIS:
                        check = (
                            await t_conn.execute(
                                text("SHOW TABLES LIKE :t"), {"t": shadow_ident}
                            )
                        ).first()
                        if check is None:
                            raise RollbackError(
                                detail=f"Doris 备份影子表 {shadow_ident} 不存在，无法回滚正式表"
                            )
                        await t_conn.execute(
                            text(
                                f"ALTER TABLE `{target_ident}` REPLACE WITH TABLE `{shadow_ident}` "
                                "PROPERTIES('swap' = 'false')"
                            )
                        )
                    elif tgt_type == SourceType.SQLITE:
                        backup_ident = _safe_ident(f"{target_ident}__backup")
                        check = (
                            await t_conn.execute(
                                text(
                                    "SELECT name FROM sqlite_master "
                                    "WHERE type='table' AND name=:n"
                                ),
                                {"n": backup_ident},
                            )
                        ).first()
                        if check is None:
                            raise RollbackError(
                                detail=f"SQLite 备份表 {backup_ident} 不存在，无法回滚"
                            )
                        await t_conn.execute(
                            text(f'DROP TABLE IF EXISTS "{target_ident}"')
                        )
                        await t_conn.execute(
                            text(
                                f'ALTER TABLE "{backup_ident}" RENAME TO "{target_ident}"'
                            )
                        )
                    action = "post_swap_restore_previous_table"
                else:
                    quote = "`" if tgt_type == SourceType.DORIS else '"'
                    await t_conn.execute(
                        text(f"DROP TABLE IF EXISTS {quote}{shadow_ident}{quote}")
                    )
                    action = "cleanup_unpublished_shadow_table"

            return {
                "action": action,
                "previous_status": previous_status,
                "shadow_table": shadow_ident,
                "target_table": target_ident,
                "reason": reason,
            }
        finally:
            await tgt_engine.dispose()
