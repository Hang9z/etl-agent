"""数据面受管执行、运行监督、质量报告、取消中断与受管回滚服务。"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.repositories import AssetsRepository
from app.execution.diagnosis import RootCauseDiagnoser
from app.execution.errors import ExecutionStateError
from app.execution.runner import DataPlaneRunner
from app.execution.schemas import (
    DispatchOutboxOut,
    RunReportOut,
    SeaTunnelOverviewOut,
)
from app.execution.seatunnel_client import SeaTunnelClient
from app.harness.capability import CapabilityIssuerVerifier
from app.harness.ledger import EvidenceLedgerService
from app.harness.models import (
    ConsumedCapability,
    ExecutionStatus,
    OutboxEvent,
    OutboxStatus,
)
from app.harness.repositories import HarnessRepository
from app.harness.schemas import ExecutionRunOut
from app.iam.errors import NotFoundError
from app.iam.models import User
from app.shared.security.auth import Ed25519KeyPair
from app.shared.security.secrets import SecretProvider
from app.studio.compiler import compute_artifact_sha256
from app.studio.contracts import EtlPlan
from app.studio.models import PipelineWatermark
from app.studio.repositories import StudioRepository


class ExecutionService:
    """衔接 Harness Outbox 与 SeaTunnel/目标库数据面的治理执行服务。"""

    def __init__(
        self,
        session: AsyncSession,
        *,
        secret_provider: SecretProvider,
        ed25519: Ed25519KeyPair,
        seatunnel_rest_url: str,
    ) -> None:
        self._session = session
        self._secrets = secret_provider
        self._ed25519 = ed25519
        self._seatunnel_url = seatunnel_rest_url
        self._assets = AssetsRepository(session)
        self._studio = StudioRepository(session)
        self._harness = HarnessRepository(session)
        self._capability = CapabilityIssuerVerifier(ed25519)
        self._ledger = EvidenceLedgerService(session, ed25519)
        self._runner = DataPlaneRunner(secret_provider)

    async def _find_outbox_for_run(
        self, project_id: int, run_id: int
    ) -> OutboxEvent | None:
        return await self._session.scalar(
            select(OutboxEvent)
            .where(
                OutboxEvent.project_id == project_id,
                OutboxEvent.aggregate_type == "execution_run",
                OutboxEvent.aggregate_id == run_id,
            )
            .order_by(OutboxEvent.id.desc())
            .limit(1)
        )

    async def dispatch_outbox(
        self,
        project_id: int,
        *,
        mode: str = "inline",
        actor: User | None = None,
    ) -> DispatchOutboxOut:
        res = await self._session.scalars(
            select(OutboxEvent)
            .where(
                OutboxEvent.project_id == project_id,
                OutboxEvent.status == OutboxStatus.PENDING.value,
                OutboxEvent.event_type == "execution.dispatch",
            )
            .order_by(OutboxEvent.id.asc())
        )
        events = list(res.all())
        run_ids: list[int] = []
        runs_out: list[ExecutionRunOut] = []

        if mode == "celery":
            from app.execution.tasks import execute_run_task

            for ev in events:
                payload = dict(ev.payload_json or {})
                run_id = int(payload["execution_run_id"])
                token = payload.get("capability_token")
                ev.status = OutboxStatus.DISPATCHED.value
                ev.dispatched_at = datetime.now(UTC)
                execute_run_task.delay(project_id, run_id, token)
                run_ids.append(run_id)
            await self._session.commit()
            return DispatchOutboxOut(
                dispatched_count=len(run_ids),
                run_ids=run_ids,
                mode=mode,
                runs=[],
            )

        for ev in events:
            payload = dict(ev.payload_json or {})
            run_id = int(payload["execution_run_id"])
            token = payload.get("capability_token")
            ev.status = OutboxStatus.DISPATCHED.value
            ev.dispatched_at = datetime.now(UTC)
            await self._session.commit()

            run_out = await self.execute_run(
                project_id,
                run_id,
                capability_token=token,
                actor=actor,
            )
            run_ids.append(run_id)
            runs_out.append(run_out)

        return DispatchOutboxOut(
            dispatched_count=len(run_ids),
            run_ids=run_ids,
            mode=mode,
            runs=runs_out,
        )

    async def execute_run(
        self,
        project_id: int,
        run_id: int,
        *,
        capability_token: str | None = None,
        actor: User | None = None,
    ) -> ExecutionRunOut:
        run = await self._harness.get_execution_run(project_id, run_id)
        if run is None:
            raise NotFoundError(detail=f"执行记录不存在: {run_id}")
        if run.status != ExecutionStatus.QUEUED.value:
            raise ExecutionStateError(
                detail=f"ExecutionRun {run_id} 当前状态为 {run.status}，仅 queued 状态可执行"
            )

        outbox = await self._find_outbox_for_run(project_id, run_id)
        resolved_token = capability_token or (
            str(outbox.payload_json.get("capability_token") or "")
            if outbox is not None
            else ""
        )
        if not resolved_token:
            raise ExecutionStateError(detail="缺少签名 Capability 执行令牌")

        # 1. Worker 侧独立验签 + jti/制品绑定核对 + ConsumedCapability 记录存在性检查
        claims = self._capability.verify(
            resolved_token,
            expected_project_id=project_id,
            expected_artifact_sha256=run.artifact_sha256,
        )
        if claims.jti != run.capability_jti:
            raise ExecutionStateError(detail="Capability jti 与 ExecutionRun 绑定不一致")

        consumed = await self._session.scalar(
            select(ConsumedCapability).where(ConsumedCapability.jti == claims.jti)
        )
        if consumed is None:
            raise ExecutionStateError(detail="Capability 尚未经过 Tool Broker 授权登记")

        version = await self._studio.get_version_by_id(project_id, run.pipeline_version_id)
        if version is None:
            raise NotFoundError(detail="关联 PipelineVersion 不存在")

        plan = EtlPlan.model_validate(version.etl_plan_json)
        if compute_artifact_sha256(plan, version.hocon_config) != run.artifact_sha256:
            raise ExecutionStateError(detail="执行前制品 SHA256 二次复核失败")

        src_conn = await self._assets.get_connection(
            project_id, plan.source_connection_id
        )
        tgt_conn = await self._assets.get_connection(
            project_id, plan.target_connection_id
        )
        if src_conn is None or tgt_conn is None:
            raise NotFoundError(detail="Pipeline 关联源/目标数据源连接不存在")

        # 2. 状态切换为 RUNNING
        run.status = ExecutionStatus.RUNNING.value
        run.started_at = datetime.now(UTC)
        if outbox is not None and outbox.status == OutboxStatus.PENDING.value:
            outbox.status = OutboxStatus.DISPATCHED.value
            outbox.dispatched_at = datetime.now(UTC)
        await self._session.commit()

        actor_id = actor.id if actor is not None else run.triggered_by
        actor_name = actor.username if actor is not None else "celery_worker"

        wm_record = await self._session.scalar(
            select(PipelineWatermark).where(
                PipelineWatermark.project_id == project_id,
                PipelineWatermark.pipeline_id == run.pipeline_id,
            )
        )
        last_watermark = wm_record.last_watermark_value if wm_record else None

        # 3. 数据面执行（QualityContract 分流 + 影子表写入 + 运行监督 + 原子 Swap）
        try:
            outcome = await self._runner.execute_run(
                plan,
                version.hocon_config,
                src_conn,
                tgt_conn,
                run_id=run.id,
                seatunnel_client=SeaTunnelClient(self._seatunnel_url),
                last_watermark=last_watermark,
            )
        except Exception as exc:
            run.status = ExecutionStatus.FAILED.value
            run.finished_at = datetime.now(UTC)
            diag = RootCauseDiagnoser.diagnose(
                plan=plan,
                quality_report=None,
                supervision_result=None,
                exception_detail=f"{type(exc).__name__}: {exc}",
            )
            run.diagnosis_json = diag.model_dump(mode="json")
            await self._ledger.append(
                project_id=project_id,
                event_type="EXECUTION_FAILED",
                actor_id=actor_id,
                actor_username=actor_name,
                resource_type="execution_run",
                resource_id=str(run.id),
                artifact_sha256=run.artifact_sha256,
                payload_json={"error": str(exc)},
            )
            await self._session.commit()
            raise

        run.status = outcome.status.value
        run.seatunnel_job_id = outcome.seatunnel_job_id
        run.metrics_json = outcome.metrics
        run.quality_report_json = outcome.quality_report.model_dump(mode="json")
        run.diagnosis_json = (
            outcome.diagnosis.model_dump(mode="json") if outcome.diagnosis else None
        )
        run.finished_at = datetime.now(UTC)

        if outcome.status == ExecutionStatus.SUCCEEDED:
            next_wm = outcome.metrics.get("next_watermark")
            if next_wm and plan.watermark_column:
                if wm_record is None:
                    self._session.add(
                        PipelineWatermark(
                            project_id=project_id,
                            pipeline_id=run.pipeline_id,
                            watermark_column=plan.watermark_column,
                            last_watermark_value=str(next_wm),
                            last_run_id=run.id,
                        )
                    )
                else:
                    wm_record.watermark_column = plan.watermark_column
                    wm_record.last_watermark_value = str(next_wm)
                    wm_record.last_run_id = run.id
            await self._ledger.append(
                project_id=project_id,
                event_type="EXECUTION_SUCCEEDED",
                actor_id=actor_id,
                actor_username=actor_name,
                resource_type="execution_run",
                resource_id=str(run.id),
                artifact_sha256=run.artifact_sha256,
                payload_json={
                    "valid_rows": outcome.quality_report.valid_rows,
                    "rejected_rows": outcome.quality_report.rejected_rows,
                    "atomic_swap_completed": outcome.atomic_swap_completed,
                    "target_table": plan.target_table,
                },
            )
        else:
            await self._ledger.append(
                project_id=project_id,
                event_type="EXECUTION_ABORTED",
                actor_id=actor_id,
                actor_username=actor_name,
                resource_type="execution_run",
                resource_id=str(run.id),
                artifact_sha256=run.artifact_sha256,
                payload_json={
                    "reject_ratio": outcome.quality_report.reject_ratio,
                    "violations": [
                        v.model_dump(mode="json")
                        for v in outcome.supervision_result.violations
                    ],
                    "shadow_table_retained": outcome.shadow_table_retained,
                },
            )
        await self._session.commit()
        return ExecutionRunOut.model_validate(run)

    async def cancel_run(
        self,
        project_id: int,
        run_id: int,
        *,
        actor: User,
        reason: str,
    ) -> ExecutionRunOut:
        run = await self._harness.get_execution_run(project_id, run_id)
        if run is None:
            raise NotFoundError(detail=f"执行记录不存在: {run_id}")
        if run.status not in (
            ExecutionStatus.QUEUED.value,
            ExecutionStatus.RUNNING.value,
        ):
            raise ExecutionStateError(
                detail=f"当前状态为 {run.status}，无法中止"
            )

        if run.seatunnel_job_id and not run.seatunnel_job_id.startswith("st_managed_"):
            try:
                await SeaTunnelClient(self._seatunnel_url).stop_job(
                    run.seatunnel_job_id
                )
            except Exception:
                pass

        run.status = ExecutionStatus.ABORTED.value
        run.finished_at = datetime.now(UTC)
        metrics = dict(run.metrics_json or {})
        metrics["cancelled_by"] = actor.username
        metrics["cancel_reason"] = reason
        logs = list(metrics.get("execution_logs") or [])
        logs.append(
            {
                "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                "level": "WARN",
                "stage": "cancel",
                "message": f"操作员 {actor.username} 手工中止任务：{reason}",
            }
        )
        metrics["execution_logs"] = logs
        run.metrics_json = metrics

        await self._ledger.append(
            project_id=project_id,
            event_type="EXECUTION_CANCELLED",
            actor_id=actor.id,
            actor_username=actor.username,
            resource_type="execution_run",
            resource_id=str(run.id),
            artifact_sha256=run.artifact_sha256,
            payload_json={"reason": reason},
        )
        await self._session.commit()
        return ExecutionRunOut.model_validate(run)

    async def rollback_run(
        self,
        project_id: int,
        run_id: int,
        *,
        actor: User,
        reason: str,
    ) -> RunReportOut:
        run = await self._harness.get_execution_run(project_id, run_id)
        if run is None:
            raise NotFoundError(detail=f"执行记录不存在: {run_id}")
        if run.status not in (
            ExecutionStatus.ABORTED.value,
            ExecutionStatus.FAILED.value,
            ExecutionStatus.SUCCEEDED.value,
        ):
            raise ExecutionStateError(
                detail=f"当前状态为 {run.status}，仅 aborted/failed/succeeded 状态支持受管回滚"
            )

        version = await self._studio.get_version_by_id(project_id, run.pipeline_version_id)
        if version is None:
            raise NotFoundError(detail="关联 PipelineVersion 不存在")
        plan = EtlPlan.model_validate(version.etl_plan_json)
        tgt_conn = await self._assets.get_connection(
            project_id, plan.target_connection_id
        )
        if tgt_conn is None:
            raise NotFoundError(detail="目标数据源连接不存在")

        prev_status = run.status
        rb_summary = await self._runner.rollback_run(
            plan,
            tgt_conn,
            previous_status=prev_status,
            reason=reason,
        )
        rb_summary["rolled_back_at"] = datetime.now(UTC).isoformat()
        rb_summary["rolled_back_by"] = actor.username

        run.status = ExecutionStatus.ROLLED_BACK.value
        metrics = dict(run.metrics_json or {})
        metrics["rollback"] = rb_summary
        run.metrics_json = metrics

        await self._ledger.append(
            project_id=project_id,
            event_type="EXECUTION_ROLLED_BACK",
            actor_id=actor.id,
            actor_username=actor.username,
            resource_type="execution_run",
            resource_id=str(run.id),
            artifact_sha256=run.artifact_sha256,
            payload_json=rb_summary,
        )
        await self._session.commit()

        return RunReportOut(
            execution_run=ExecutionRunOut.model_validate(run),
            metrics=run.metrics_json,
            quality_report=run.quality_report_json,
            diagnosis=run.diagnosis_json,
            rollback_summary=rb_summary,
        )

    async def get_run_report(self, project_id: int, run_id: int) -> RunReportOut:
        run = await self._harness.get_execution_run(project_id, run_id)
        if run is None:
            raise NotFoundError(detail=f"执行记录不存在: {run_id}")
        metrics = dict(run.metrics_json or {})
        return RunReportOut(
            execution_run=ExecutionRunOut.model_validate(run),
            metrics=metrics,
            quality_report=dict(run.quality_report_json or {}),
            diagnosis=run.diagnosis_json,
            rollback_summary=metrics.get("rollback"),
        )

    async def get_seatunnel_overview(self) -> SeaTunnelOverviewOut:
        client = SeaTunnelClient(self._seatunnel_url)
        try:
            ov = await client.overview()
            jobs = await client.running_jobs()
            return SeaTunnelOverviewOut(
                reachable=True,
                rest_url=self._seatunnel_url,
                overview=ov,
                running_jobs=jobs,
            )
        except Exception as exc:
            return SeaTunnelOverviewOut(
                reachable=False,
                rest_url=self._seatunnel_url,
                error=f"{type(exc).__name__}: {exc}",
            )
