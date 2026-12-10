"""数据面受管执行器：SeaTunnel REST 提交/轮询、异构源抽取、质量分流、分批监督、多方言影子表 Swap 与回滚。"""

import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.assets.connectors import (
    ClickHouseIntrospector,
    FileIntrospector,
    RestApiIntrospector,
    S3MinioIntrospector,
)
from app.assets.models import DataConnection, SourceType
from app.execution.diagnosis import DiagnosisReport, RootCauseDiagnoser
from app.execution.errors import ExecutionEngineError, RollbackError
from app.execution.quality import QualityEvaluator, QualityReport
from app.execution.seatunnel_client import SeaTunnelClient
from app.execution.supervision import RuntimeSupervisor, SupervisionResult
from app.harness.models import ExecutionStatus
from app.shared.config.app_config import ROOT_DIR
from app.shared.security.secrets import SecretProvider
from app.studio.contracts import DedupStrategy, EtlPlan, SyncMode, WriteMode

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


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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
    default_ports = {
        SourceType.DORIS: 9030,
        SourceType.POSTGRESQL: 5432,
        SourceType.ORACLE: 1521,
        SourceType.MYSQL: 3306,
    }
    port = int(cfg.get("port") or default_ports.get(st, 3306))
    if st in (SourceType.MYSQL, SourceType.DORIS):
        driver = "mysql+asyncmy"
    elif st == SourceType.POSTGRESQL:
        driver = "postgresql+psycopg"
    elif st == SourceType.ORACLE:
        driver = "oracle+oracledb"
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


async def _ensure_error_table(
    conn: Any, error_table: str, dialect: SourceType
) -> None:
    ident = _safe_ident(error_table)
    if dialect == SourceType.SQLITE:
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
    elif dialect == SourceType.DORIS:
        await conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS `{ident}` (
                    run_id VARCHAR(64) NOT NULL,
                    error_code VARCHAR(64),
                    error_reason VARCHAR(512),
                    raw_record STRING,
                    created_at VARCHAR(64)
                )
                DUPLICATE KEY (run_id)
                DISTRIBUTED BY HASH(run_id) BUCKETS 2
                PROPERTIES ("replication_num" = "1")
                """
            )
        )
    elif dialect == SourceType.MYSQL:
        await conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS `{ident}` (
                    run_id VARCHAR(64) NOT NULL,
                    error_code VARCHAR(64),
                    error_reason VARCHAR(512),
                    raw_record TEXT,
                    created_at VARCHAR(64)
                )
                """
            )
        )
    elif dialect == SourceType.POSTGRESQL:
        await conn.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS "{ident}" (
                    run_id VARCHAR(64) NOT NULL,
                    error_code VARCHAR(64),
                    error_reason VARCHAR(512),
                    raw_record TEXT,
                    created_at VARCHAR(64)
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


async def _prepare_shadow_table(
    conn: Any,
    *,
    tgt_type: SourceType,
    target_ident: str,
    shadow_ident: str,
    error_ident: str,
) -> None:
    if tgt_type in (SourceType.DORIS, SourceType.MYSQL):
        await conn.execute(text(f"DROP TABLE IF EXISTS `{shadow_ident}`"))
        await conn.execute(text(f"CREATE TABLE `{shadow_ident}` LIKE `{target_ident}`"))
    elif tgt_type == SourceType.POSTGRESQL:
        await conn.execute(text(f'DROP TABLE IF EXISTS "{shadow_ident}"'))
        await conn.execute(
            text(f'CREATE TABLE "{shadow_ident}" (LIKE "{target_ident}" INCLUDING ALL)')
        )
    elif tgt_type == SourceType.SQLITE:
        await _clone_table_sqlite(conn, target_ident, shadow_ident)
    else:
        raise ExecutionEngineError(detail=f"暂未实现影子表发布方言: {tgt_type.value}")

    await _ensure_error_table(conn, error_ident, tgt_type)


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


async def _delete_conflicting_pks(
    conn: Any,
    *,
    table_ident: str,
    primary_keys: list[str],
    rows: list[dict[str, Any]],
    dialect: SourceType,
) -> None:
    if not primary_keys or not rows:
        return
    pk_idents = [_safe_ident(pk) for pk in primary_keys]
    quote = "`" if dialect in (SourceType.MYSQL, SourceType.DORIS) else '"'
    where_clause = " AND ".join(f"{quote}{pk}{quote} = :{pk}" for pk in pk_idents)
    delete_sql = text(f"DELETE FROM {quote}{table_ident}{quote} WHERE {where_clause}")
    pk_params = [
        {pk: row[pk] for pk in pk_idents if pk in row}
        for row in rows
        if all(pk in row and row[pk] is not None for pk in pk_idents)
    ]
    if pk_params:
        await conn.execute(delete_sql, pk_params)


def _dedup_rows_in_memory(
    rows: list[dict[str, Any]], plan: EtlPlan
) -> list[dict[str, Any]]:
    if not rows or not plan.primary_keys or plan.dedup_strategy == DedupStrategy.NONE:
        return rows
    pks = plan.primary_keys
    wm = plan.watermark_column
    deduped: dict[tuple[Any, ...], dict[str, Any]] = {}
    passthrough: list[dict[str, Any]] = []
    for row in rows:
        if not all(pk in row for pk in pks):
            passthrough.append(row)
            continue
        key = tuple(row[pk] for pk in pks)
        if key not in deduped:
            deduped[key] = row
        elif plan.dedup_strategy == DedupStrategy.LAST_WRITE_WINS and wm:
            if str(row.get(wm) or "") >= str(deduped[key].get(wm) or ""):
                deduped[key] = row
        else:
            deduped[key] = row
    return list(deduped.values()) + passthrough


async def _atomic_swap_tables(
    conn: Any,
    *,
    tgt_type: SourceType,
    target_ident: str,
    shadow_ident: str,
) -> None:
    backup_ident = _safe_ident(f"{target_ident}__backup")
    if tgt_type == SourceType.DORIS:
        await conn.execute(
            text(
                f"ALTER TABLE `{target_ident}` REPLACE WITH TABLE `{shadow_ident}` "
                "PROPERTIES('swap' = 'true')"
            )
        )
    elif tgt_type == SourceType.MYSQL:
        await conn.execute(text(f"DROP TABLE IF EXISTS `{backup_ident}`"))
        await conn.execute(
            text(
                f"RENAME TABLE `{target_ident}` TO `{backup_ident}`, "
                f"`{shadow_ident}` TO `{target_ident}`"
            )
        )
    elif tgt_type == SourceType.POSTGRESQL:
        await conn.execute(text(f'DROP TABLE IF EXISTS "{backup_ident}"'))
        await conn.execute(
            text(f'ALTER TABLE "{target_ident}" RENAME TO "{backup_ident}"')
        )
        await conn.execute(
            text(f'ALTER TABLE "{shadow_ident}" RENAME TO "{target_ident}"')
        )
    elif tgt_type == SourceType.SQLITE:
        await conn.execute(text(f'DROP TABLE IF EXISTS "{backup_ident}"'))
        await conn.execute(
            text(f'ALTER TABLE "{target_ident}" RENAME TO "{backup_ident}"')
        )
        await conn.execute(
            text(f'ALTER TABLE "{shadow_ident}" RENAME TO "{target_ident}"')
        )


def _extract_max_watermark(
    rows: list[dict[str, Any]], watermark_column: str | None
) -> str | None:
    if not rows or not watermark_column:
        return None
    vals = [
        str(r[watermark_column])
        for r in rows
        if watermark_column in r and r[watermark_column] is not None
    ]
    return max(vals) if vals else None


class DataPlaneRunner:
    """负责安全物化凭据并执行 ETL 数据搬运、质量分流、监督与影子表原子发布/回滚。"""

    def __init__(self, secret_provider: SecretProvider) -> None:
        self._secrets = secret_provider

    async def _decrypt_conn_secret(self, conn: DataConnection) -> str | None:
        if not conn.secret_ref:
            return None
        return await self._secrets.decrypt_or_fetch(conn.secret_ref)

    async def _extract_source_rows(
        self,
        source_conn: DataConnection,
        src_secret: str | None,
        plan: EtlPlan,
        *,
        last_watermark: str | None,
    ) -> tuple[list[dict[str, Any]], str]:
        src_type = SourceType(source_conn.source_type)
        bounded_limit = plan.supervision_contract.max_read_rows + 1
        raw_sql = (
            plan.join_sql.strip().rstrip(";")
            if plan.join_sql.strip()
            else f"SELECT * FROM {_safe_ident(plan.source_tables[0])}"
        )
        raw_sql = raw_sql.replace("${watermark}", ":watermark")

        if src_type in (
            SourceType.MYSQL,
            SourceType.DORIS,
            SourceType.POSTGRESQL,
            SourceType.SQLITE,
            SourceType.ORACLE,
        ):
            src_engine = _build_data_engine(source_conn, src_secret)
            try:
                if src_type == SourceType.ORACLE:
                    wrapped_sql = (
                        f"SELECT * FROM ({raw_sql}) _etl_src "
                        f"FETCH FIRST {bounded_limit} ROWS ONLY"
                    )
                else:
                    wrapped_sql = (
                        f"SELECT * FROM ({raw_sql}) AS _etl_src LIMIT {bounded_limit}"
                    )
                async with src_engine.connect() as s_conn:
                    params = (
                        {"watermark": last_watermark or "1970-01-01 00:00:00"}
                        if ":watermark" in wrapped_sql
                        else {}
                    )
                    result = await s_conn.execute(text(wrapped_sql), params)
                    col_names = list(result.keys())
                    rows = [
                        dict(zip(col_names, row, strict=True))
                        for row in result.fetchall()
                    ]
                return rows, "jdbc"
            finally:
                await src_engine.dispose()

        if src_type == SourceType.CLICKHOUSE:
            ch = ClickHouseIntrospector(source_conn.config_json or {}, src_secret)
            return await ch.fetch_rows(raw_sql, limit=bounded_limit), "clickhouse_http"

        if src_type in (
            SourceType.CSV,
            SourceType.EXCEL,
            SourceType.JSON,
            SourceType.PARQUET,
        ):
            fi = FileIntrospector(src_type, source_conn.config_json or {})
            return await fi.fetch_rows(limit=bounded_limit), f"file_{src_type.value}"

        if src_type == SourceType.S3:
            s3 = S3MinioIntrospector(source_conn.config_json or {}, src_secret)
            return await s3.fetch_rows(plan.source_tables[0], limit=bounded_limit), "s3"

        if src_type == SourceType.REST_API:
            api_src = RestApiIntrospector(source_conn.config_json or {}, src_secret)
            return await api_src.fetch_rows(limit=bounded_limit), "rest_api"

        raise ExecutionEngineError(detail=f"暂不支持的数据源抽取类型: {src_type.value}")

    async def execute_run(
        self,
        plan: EtlPlan,
        hocon_config: str,
        source_conn: DataConnection,
        target_conn: DataConnection,
        *,
        run_id: int,
        seatunnel_client: SeaTunnelClient | None = None,
        last_watermark: str | None = None,
    ) -> RunExecutionOutcome:
        t0 = time.perf_counter()
        execution_logs: list[dict[str, Any]] = []
        throughput_series: list[dict[str, Any]] = []

        def _log(level: str, stage: str, msg: str) -> None:
            execution_logs.append(
                {
                    "ts": _now_iso(),
                    "level": level,
                    "stage": stage,
                    "message": msg,
                }
            )

        src_secret = await self._decrypt_conn_secret(source_conn)
        tgt_secret = await self._decrypt_conn_secret(target_conn)

        materialized = SeaTunnelClient.hocon_to_seatunnel_json(
            hocon_config,
            {
                f"conn_{source_conn.id}": src_secret or "",
                f"conn_{target_conn.id}": tgt_secret or "",
            },
        )
        _log("INFO", "secret_materialize", "已在内存完成 Secret 占位符物化（零明文落盘）")

        st_version: str | None = None
        remote_job_id: str | None = None
        engine_mode = "seatunnel_managed_batch"

        if seatunnel_client is not None:
            try:
                ov = await seatunnel_client.overview()
                st_version = str(ov.get("projectVersion") or "2.3.8")
                _log("INFO", "seatunnel_probe", f"SeaTunnel Zeta {st_version} 集群在线")

                can_submit_remote = (
                    source_conn.source_type != SourceType.SQLITE.value
                    and target_conn.source_type != SourceType.SQLITE.value
                    and not plan.quality_contract.rules
                )
                if can_submit_remote:
                    try:
                        sub = await seatunnel_client.submit_job(materialized)
                        cand_id = str(sub.get("jobId") or "").strip()
                        if cand_id:
                            remote_job_id = cand_id
                            _log(
                                "INFO",
                                "seatunnel_submit",
                                f"已提交 SeaTunnel REST 作业 jobId={remote_job_id}",
                            )

                            async def _on_poll(info: dict[str, Any]) -> bool:
                                job_metrics = dict(info.get("metrics") or {})
                                r_cnt = int(job_metrics.get("readRowCount") or 0)
                                w_cnt = int(job_metrics.get("writeRowCount") or 0)
                                w_bytes = int(job_metrics.get("writeBytes") or 0)
                                elapsed = max(time.perf_counter() - t0, 0.001)
                                throughput_series.append(
                                    {
                                        "batch_no": len(throughput_series) + 1,
                                        "elapsed_seconds": round(elapsed, 3),
                                        "read_rows": r_cnt,
                                        "valid_rows": w_cnt,
                                        "rejected_rows": 0,
                                        "throughput_rows_per_sec": round(r_cnt / elapsed, 2),
                                        "reject_ratio": 0.0,
                                    }
                                )
                                sup = RuntimeSupervisor.evaluate(
                                    plan,
                                    read_rows=r_cnt,
                                    valid_rows=w_cnt,
                                    rejected_rows=0,
                                    written_bytes=w_bytes,
                                    duration_seconds=elapsed,
                                )
                                if not sup.passed:
                                    _log(
                                        "ERROR",
                                        "seatunnel_supervision",
                                        f"SeaTunnel 作业 {remote_job_id} 触发监督硬中断",
                                    )
                                    return False
                                return True

                            final_info = await seatunnel_client.wait_for_job(
                                remote_job_id,
                                poll_interval=0.1,
                                max_wait_seconds=30.0,
                                on_poll=_on_poll,
                            )
                            job_status = str(final_info.get("jobStatus") or "").upper()
                            job_metrics = dict(final_info.get("metrics") or {})
                            r_cnt = int(job_metrics.get("readRowCount") or 0)
                            w_cnt = int(job_metrics.get("writeRowCount") or 0)
                            w_bytes = int(job_metrics.get("writeBytes") or 0)
                            elapsed = max(time.perf_counter() - t0, 0.001)
                            sup_res = RuntimeSupervisor.evaluate(
                                plan,
                                read_rows=r_cnt,
                                valid_rows=w_cnt,
                                rejected_rows=0,
                                written_bytes=w_bytes,
                                duration_seconds=elapsed,
                            )
                            q_report = QualityReport(
                                total_read_rows=r_cnt,
                                valid_rows=w_cnt,
                                rejected_rows=0,
                                reject_ratio=0.0,
                                error_table=plan.quality_contract.error_table,
                                error_code_counts={},
                                sample_rejected_records=[],
                            )
                            shadow_ident = _safe_ident(plan.shadow_table)
                            target_ident = _safe_ident(plan.target_table)
                            metrics_out: dict[str, Any] = {
                                "read_rows": r_cnt,
                                "valid_rows": w_cnt,
                                "rejected_rows": 0,
                                "written_bytes": w_bytes,
                                "duration_seconds": round(elapsed, 4),
                                "throughput_rows_per_sec": round(r_cnt / elapsed, 2),
                                "output_amplification": round(
                                    (w_cnt / r_cnt) if r_cnt > 0 else 0.0, 4
                                ),
                                "reject_ratio": 0.0,
                                "shadow_table": shadow_ident,
                                "target_table": target_ident,
                                "seatunnel_cluster_version": st_version,
                                "execution_engine_mode": "seatunnel_zeta_rest",
                                "seatunnel_job_status": job_status,
                                "previous_watermark": last_watermark,
                                "next_watermark": last_watermark,
                                "supervision_warnings": [
                                    w.model_dump(mode="json") for w in sup_res.warnings
                                ],
                                "throughput_series": throughput_series,
                                "execution_logs": execution_logs,
                            }
                            if job_status != "FINISHED" or not sup_res.passed:
                                diag = RootCauseDiagnoser.diagnose(
                                    plan=plan,
                                    quality_report=q_report,
                                    supervision_result=sup_res,
                                    exception_detail=(
                                        None
                                        if not sup_res.passed
                                        else f"SeaTunnel 作业状态异常: {job_status}"
                                    ),
                                )
                                metrics_out["atomic_swap_completed"] = False
                                metrics_out["shadow_table_retained"] = True
                                metrics_out["supervision_action"] = "hard_abort"
                                return RunExecutionOutcome(
                                    status=ExecutionStatus.ABORTED,
                                    seatunnel_job_id=remote_job_id,
                                    metrics=metrics_out,
                                    quality_report=q_report,
                                    supervision_result=sup_res,
                                    diagnosis=diag,
                                    atomic_swap_completed=False,
                                    shadow_table_retained=True,
                                )

                            swap_done = False
                            if plan.write_mode == WriteMode.SHADOW_SWAP:
                                tgt_engine = _build_data_engine(target_conn, tgt_secret)
                                try:
                                    async with tgt_engine.begin() as t_conn:
                                        await _atomic_swap_tables(
                                            t_conn,
                                            tgt_type=SourceType(target_conn.source_type),
                                            target_ident=target_ident,
                                            shadow_ident=shadow_ident,
                                        )
                                    swap_done = True
                                    _log("INFO", "atomic_swap", f"已完成原子 Swap 发布正式表 {target_ident}")
                                finally:
                                    await tgt_engine.dispose()
                            metrics_out["atomic_swap_completed"] = swap_done
                            metrics_out["shadow_table_retained"] = not swap_done
                            metrics_out["supervision_action"] = sup_res.action
                            return RunExecutionOutcome(
                                status=ExecutionStatus.SUCCEEDED,
                                seatunnel_job_id=remote_job_id,
                                metrics=metrics_out,
                                quality_report=q_report,
                                supervision_result=sup_res,
                                diagnosis=None,
                                atomic_swap_completed=swap_done,
                                shadow_table_retained=not swap_done,
                            )
                    except Exception as exc:
                        _log(
                            "WARN",
                            "seatunnel_submit",
                            f"SeaTunnel REST 作业提交失败 ({exc})，降级为受管数据面引擎",
                        )
                        engine_mode = "seatunnel_fallback_managed"
            except Exception as exc:
                logger.debug("SeaTunnel REST 不可达，降级直连受管数据面引擎: {}", exc)
                _log("WARN", "seatunnel_probe", f"SeaTunnel REST 不可达，降级受管执行: {exc}")

        tgt_engine = _build_data_engine(target_conn, tgt_secret)
        tgt_type = SourceType(target_conn.source_type)

        shadow_ident = _safe_ident(plan.shadow_table)
        target_ident = _safe_ident(plan.target_table)
        error_ident = _safe_ident(plan.quality_contract.error_table)

        try:
            extracted_rows, src_mode = await self._extract_source_rows(
                source_conn, src_secret, plan, last_watermark=last_watermark
            )
            _log(
                "INFO",
                "extract",
                f"从源端 ({src_mode}) 抽取 {len(extracted_rows)} 行（upper_watermark={last_watermark or '1970-01-01 00:00:00'}）",
            )

            # 分批质量校验、流式吞吐采样与硬资源上限检查
            total_rows = len(extracted_rows)
            batch_size = max(1, (total_rows + 3) // 4) if total_rows > 1 else 1
            batches = (
                [
                    extracted_rows[i : i + batch_size]
                    for i in range(0, total_rows, batch_size)
                ]
                if total_rows > 0
                else [[]]
            )

            valid_rows: list[dict[str, Any]] = []
            rejected_rows: list[dict[str, Any]] = []
            error_code_counts: dict[str, int] = {}
            sample_rejected: list[dict[str, Any]] = []
            cumulative_read = 0
            cumulative_bytes = 0
            early_resource_abort = False

            for batch_idx, batch in enumerate(batches, start=1):
                b_valid, b_rej, b_rep = QualityEvaluator.evaluate_rows(
                    batch, plan, run_id=run_id
                )
                valid_rows.extend(b_valid)
                rejected_rows.extend(b_rej)
                for code, cnt in b_rep.error_code_counts.items():
                    error_code_counts[code] = error_code_counts.get(code, 0) + cnt
                for sample in b_rep.sample_rejected_records:
                    if len(sample_rejected) < 10:
                        sample_rejected.append(sample)

                cumulative_read += len(batch)
                cumulative_bytes += sum(
                    len(json.dumps(r, ensure_ascii=False, default=str).encode("utf-8"))
                    for r in b_valid
                )
                elapsed = max(time.perf_counter() - t0, 0.001)
                rej_ratio = (
                    round(len(rejected_rows) / cumulative_read, 4)
                    if cumulative_read > 0
                    else 0.0
                )
                throughput_series.append(
                    {
                        "batch_no": batch_idx,
                        "elapsed_seconds": round(elapsed, 4),
                        "read_rows": cumulative_read,
                        "valid_rows": len(valid_rows),
                        "rejected_rows": len(rejected_rows),
                        "throughput_rows_per_sec": round(cumulative_read / elapsed, 2),
                        "reject_ratio": rej_ratio,
                    }
                )

                sup_cfg = plan.supervision_contract
                amp_now = (len(valid_rows) / cumulative_read) if cumulative_read > 0 else 0.0
                if (
                    cumulative_read > sup_cfg.max_read_rows
                    or cumulative_bytes > sup_cfg.max_write_bytes
                    or elapsed > sup_cfg.max_duration_seconds
                    or amp_now > sup_cfg.max_output_amplification
                ):
                    early_resource_abort = True
                    _log(
                        "ERROR",
                        "supervision_stream",
                        f"第 {batch_idx} 批触发流式资源硬上限熔断，终止后续拉取",
                    )
                    break

            valid_rows = _dedup_rows_in_memory(valid_rows, plan)
            read_count = cumulative_read if early_resource_abort else total_rows
            overall_ratio = (
                round(len(rejected_rows) / read_count, 4) if read_count > 0 else 0.0
            )
            quality_report = QualityReport(
                total_read_rows=read_count,
                valid_rows=len(valid_rows),
                rejected_rows=len(rejected_rows),
                reject_ratio=overall_ratio,
                error_table=plan.quality_contract.error_table,
                error_code_counts=error_code_counts,
                sample_rejected_records=sample_rejected,
            )

            # 写入影子表与错误表（二次增量同步保留历史存量并按主键合并更新）
            async with tgt_engine.begin() as t_conn:
                await _prepare_shadow_table(
                    t_conn,
                    tgt_type=tgt_type,
                    target_ident=target_ident,
                    shadow_ident=shadow_ident,
                    error_ident=error_ident,
                )
                if plan.sync_mode == SyncMode.INCREMENTAL and last_watermark is not None:
                    quote = "`" if tgt_type in (SourceType.MYSQL, SourceType.DORIS) else '"'
                    await t_conn.execute(
                        text(
                            f"INSERT INTO {quote}{shadow_ident}{quote} "
                            f"SELECT * FROM {quote}{target_ident}{quote}"
                        )
                    )
                    await _delete_conflicting_pks(
                        t_conn,
                        table_ident=shadow_ident,
                        primary_keys=plan.primary_keys,
                        rows=valid_rows,
                        dialect=tgt_type,
                    )
                    _log("INFO", "shadow_merge", "增量合并模式：已保留存量数据并按主键覆写更新")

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

            _log(
                "INFO",
                "quality_route",
                f"有效写入影子表 {len(valid_rows)} 行，错误分流 {len(rejected_rows)} 行",
            )

            duration_sec = max(time.perf_counter() - t0, 0.001)
            amplification = (len(valid_rows) / read_count) if read_count > 0 else 0.0
            throughput = round(read_count / duration_sec, 2)

            sup_res = RuntimeSupervisor.evaluate(
                plan,
                read_rows=read_count,
                valid_rows=len(valid_rows),
                rejected_rows=len(rejected_rows),
                written_bytes=cumulative_bytes,
                duration_seconds=duration_sec,
            )

            if sup_res.warnings:
                for w in sup_res.warnings:
                    _log("WARN", "supervision_warn", w.message)

            next_wm = _extract_max_watermark(valid_rows, plan.watermark_column) or last_watermark
            metrics: dict[str, Any] = {
                "read_rows": read_count,
                "valid_rows": len(valid_rows),
                "rejected_rows": len(rejected_rows),
                "written_bytes": cumulative_bytes,
                "duration_seconds": round(duration_sec, 4),
                "throughput_rows_per_sec": throughput,
                "output_amplification": round(amplification, 4),
                "reject_ratio": quality_report.reject_ratio,
                "shadow_table": shadow_ident,
                "target_table": target_ident,
                "seatunnel_cluster_version": st_version,
                "execution_engine_mode": engine_mode,
                "previous_watermark": last_watermark,
                "next_watermark": next_wm,
                "supervision_warnings": [
                    w.model_dump(mode="json") for w in sup_res.warnings
                ],
                "throughput_series": throughput_series,
                "execution_logs": execution_logs,
            }

            seatunnel_job_id = (
                f"st_zeta_{st_version}_{run_id}"
                if st_version
                else f"st_managed_{run_id}"
            )

            if not sup_res.passed:
                _log("ERROR", "supervision_abort", "运行时监督触发硬中断，已拦截正式表 Swap")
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

            # 质量达标：执行原子 Swap 将影子表无缝切换为正式表
            async with tgt_engine.begin() as t_conn:
                await _atomic_swap_tables(
                    t_conn,
                    tgt_type=tgt_type,
                    target_ident=target_ident,
                    shadow_ident=shadow_ident,
                )
            _log("INFO", "atomic_swap", f"已完成原子 Swap 发布正式表 {target_ident}")

            metrics["atomic_swap_completed"] = True
            metrics["shadow_table_retained"] = False
            metrics["supervision_action"] = sup_res.action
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
        backup_ident = _safe_ident(f"{target_ident}__backup")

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
                    elif tgt_type == SourceType.MYSQL:
                        check = (
                            await t_conn.execute(
                                text("SHOW TABLES LIKE :t"), {"t": backup_ident}
                            )
                        ).first()
                        if check is None:
                            raise RollbackError(
                                detail=f"MySQL 备份表 {backup_ident} 不存在，无法回滚"
                            )
                        await t_conn.execute(text(f"DROP TABLE IF EXISTS `{target_ident}`"))
                        await t_conn.execute(
                            text(f"RENAME TABLE `{backup_ident}` TO `{target_ident}`")
                        )
                    elif tgt_type == SourceType.POSTGRESQL:
                        check = (
                            await t_conn.execute(
                                text(
                                    "SELECT 1 FROM information_schema.tables "
                                    "WHERE table_name = :t"
                                ),
                                {"t": backup_ident},
                            )
                        ).first()
                        if check is None:
                            raise RollbackError(
                                detail=f"PostgreSQL 备份表 {backup_ident} 不存在，无法回滚"
                            )
                        await t_conn.execute(text(f'DROP TABLE IF EXISTS "{target_ident}"'))
                        await t_conn.execute(
                            text(f'ALTER TABLE "{backup_ident}" RENAME TO "{target_ident}"')
                        )
                    elif tgt_type == SourceType.SQLITE:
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
                    quote = "`" if tgt_type in (SourceType.DORIS, SourceType.MYSQL) else '"'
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
