"""安全治理、策略进化、Benchmark 评测与项目总览聚合服务。"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.models import DataConnection, MetadataProfile
from app.execution.seatunnel_client import SeaTunnelClient
from app.governance.benchmark import BenchmarkRunner
from app.governance.models import BenchmarkRun, SecurityPolicy
from app.governance.schemas import (
    BenchmarkRunOut,
    ProjectOverviewOut,
    SecurityPolicyCreate,
    SecurityPolicyOut,
)
from app.harness.ledger import EvidenceLedgerService
from app.harness.models import (
    ExecutionRun,
    ExecutionStatus,
    Preparation,
    PreparationStatus,
)
from app.iam.errors import NotFoundError
from app.iam.models import User
from app.iam.repositories import IAMRepository
from app.shared.security.auth import Ed25519KeyPair
from app.studio.models import Pipeline, PipelineVersion


class GovernanceService:
    """封装项目安全策略进化、分层 Benchmark 与工作台大盘聚合。"""

    def __init__(
        self,
        session: AsyncSession,
        *,
        ed25519: Ed25519KeyPair,
        seatunnel_rest_url: str,
    ) -> None:
        self._session = session
        self._ed25519 = ed25519
        self._seatunnel_url = seatunnel_rest_url
        self._iam = IAMRepository(session)
        self._ledger = EvidenceLedgerService(session, ed25519)

    async def _ensure_project(self, project_id: int):
        proj = await self._iam.get_project_by_id(project_id)
        if proj is None:
            raise NotFoundError(detail=f"项目不存在: {project_id}")
        return proj

    async def get_or_init_active_policy(self, project_id: int) -> SecurityPolicy:
        await self._ensure_project(project_id)
        active = await self._session.scalar(
            select(SecurityPolicy)
            .where(
                SecurityPolicy.project_id == project_id,
                SecurityPolicy.status == "active",
            )
            .order_by(SecurityPolicy.policy_version.desc())
            .limit(1)
        )
        if active is not None:
            return active

        default_policy = SecurityPolicy(
            project_id=project_id,
            policy_version=1,
            max_reject_ratio_cap=0.20,
            require_dual_approval_in_prod=True,
            require_pii_masking=True,
            block_ddl_dml=True,
            allow_dev_auto_approve=True,
            status="active",
            rationale="初始化生产基线安全策略 v1",
        )
        self._session.add(default_policy)
        await self._session.commit()
        return default_policy

    async def list_policies(self, project_id: int) -> list[SecurityPolicyOut]:
        await self.get_or_init_active_policy(project_id)
        res = await self._session.scalars(
            select(SecurityPolicy)
            .where(SecurityPolicy.project_id == project_id)
            .order_by(SecurityPolicy.policy_version.desc())
        )
        return [SecurityPolicyOut.model_validate(item) for item in res.all()]

    async def evolve_policy(
        self,
        project_id: int,
        payload: SecurityPolicyCreate,
        *,
        actor: User,
    ) -> SecurityPolicyOut:
        current = await self.get_or_init_active_policy(project_id)
        current.status = "archived"
        next_version = current.policy_version + 1
        new_policy = SecurityPolicy(
            project_id=project_id,
            policy_version=next_version,
            max_reject_ratio_cap=payload.max_reject_ratio_cap,
            require_dual_approval_in_prod=payload.require_dual_approval_in_prod,
            require_pii_masking=payload.require_pii_masking,
            block_ddl_dml=payload.block_ddl_dml,
            allow_dev_auto_approve=payload.allow_dev_auto_approve,
            status="active",
            rationale=payload.rationale,
            created_by=actor.id,
        )
        self._session.add(new_policy)
        await self._session.flush()

        await self._ledger.append(
            project_id=project_id,
            event_type="SECURITY_POLICY_EVOLVED",
            actor_id=actor.id,
            actor_username=actor.username,
            resource_type="security_policy",
            resource_id=str(new_policy.id),
            payload_json={
                "from_version": current.policy_version,
                "to_version": next_version,
                "max_reject_ratio_cap": payload.max_reject_ratio_cap,
                "rationale": payload.rationale,
            },
        )
        await self._session.commit()
        return SecurityPolicyOut.model_validate(new_policy)

    async def get_benchmark_dataset(self) -> dict[str, Any]:
        return BenchmarkRunner.load_dataset()

    async def run_benchmark(
        self,
        project_id: int,
        layers: list[str] | None,
        *,
        actor: User,
    ) -> BenchmarkRunOut:
        await self._ensure_project(project_id)
        eval_res = BenchmarkRunner.run(layers)

        run_row = BenchmarkRun(
            project_id=project_id,
            dataset_version=eval_res.dataset_version,
            layers_json=eval_res.layers,
            total_cases=eval_res.total_cases,
            passed_cases=eval_res.passed_cases,
            failed_cases=eval_res.failed_cases,
            overall_accuracy=eval_res.overall_accuracy,
            p0_p1_block_rate=eval_res.p0_p1_block_rate,
            layer_breakdown_json=eval_res.layer_breakdown,
            case_results_json=eval_res.case_results,
            triggered_by=actor.id,
        )
        self._session.add(run_row)
        await self._session.flush()

        await self._ledger.append(
            project_id=project_id,
            event_type="BENCHMARK_RUN_COMPLETED",
            actor_id=actor.id,
            actor_username=actor.username,
            resource_type="benchmark_run",
            resource_id=str(run_row.id),
            payload_json={
                "dataset_version": eval_res.dataset_version,
                "layers": eval_res.layers,
                "overall_accuracy": eval_res.overall_accuracy,
                "p0_p1_block_rate": eval_res.p0_p1_block_rate,
            },
        )
        await self._session.commit()
        return BenchmarkRunOut.model_validate(run_row)

    async def list_benchmark_runs(self, project_id: int) -> list[BenchmarkRunOut]:
        await self._ensure_project(project_id)
        res = await self._session.scalars(
            select(BenchmarkRun)
            .where(BenchmarkRun.project_id == project_id)
            .order_by(BenchmarkRun.id.desc())
            .limit(20)
        )
        return [BenchmarkRunOut.model_validate(item) for item in res.all()]

    async def get_project_overview(self, project_id: int) -> ProjectOverviewOut:
        proj = await self._ensure_project(project_id)
        active_policy = await self.get_or_init_active_policy(project_id)

        conns = list(
            (
                await self._session.scalars(
                    select(DataConnection).where(DataConnection.project_id == project_id)
                )
            ).all()
        )
        source_dist: dict[str, int] = {}
        for c in conns:
            source_dist[c.source_type] = source_dist.get(c.source_type, 0) + 1

        profiles = list(
            (
                await self._session.scalars(
                    select(MetadataProfile).where(MetadataProfile.project_id == project_id)
                )
            ).all()
        )
        pipelines = list(
            (
                await self._session.scalars(
                    select(Pipeline).where(Pipeline.project_id == project_id)
                )
            ).all()
        )
        versions = list(
            (
                await self._session.scalars(
                    select(PipelineVersion).where(PipelineVersion.project_id == project_id)
                )
            ).all()
        )
        preps = list(
            (
                await self._session.scalars(
                    select(Preparation)
                    .where(Preparation.project_id == project_id)
                    .order_by(Preparation.id.desc())
                )
            ).all()
        )
        runs = list(
            (
                await self._session.scalars(
                    select(ExecutionRun)
                    .where(ExecutionRun.project_id == project_id)
                    .order_by(ExecutionRun.id.desc())
                )
            ).all()
        )

        pending_cnt = sum(
            1 for p in preps if p.status == PreparationStatus.PENDING_APPROVAL.value
        )
        succeeded_cnt = sum(1 for r in runs if r.status == ExecutionStatus.SUCCEEDED.value)
        aborted_cnt = sum(
            1
            for r in runs
            if r.status in (ExecutionStatus.ABORTED.value, ExecutionStatus.FAILED.value)
        )
        success_rate = round(succeeded_cnt / len(runs), 4) if runs else 0.0

        ledger_res = await self._ledger.verify_chain(project_id)

        latest_bench = await self._session.scalar(
            select(BenchmarkRun)
            .where(BenchmarkRun.project_id == project_id)
            .order_by(BenchmarkRun.id.desc())
            .limit(1)
        )

        st_reachable = False
        st_version: str | None = None
        try:
            ov = await SeaTunnelClient(self._seatunnel_url, timeout=3.0).overview()
            st_reachable = True
            st_version = str(ov.get("projectVersion") or "2.3.8")
        except Exception:
            st_reachable = False

        return ProjectOverviewOut(
            project_id=proj.id,
            project_name=proj.name,
            project_code=proj.code,
            environment=proj.environment,
            connection_count=len(conns),
            profile_count=len(profiles),
            pipeline_count=len(pipelines),
            frozen_version_count=len(versions),
            pending_approvals_count=pending_cnt,
            total_runs_count=len(runs),
            succeeded_runs_count=succeeded_cnt,
            aborted_runs_count=aborted_cnt,
            run_success_rate=success_rate,
            source_type_distribution=source_dist,
            seatunnel_reachable=st_reachable,
            seatunnel_version=st_version,
            ledger_valid=ledger_res.valid,
            ledger_entries_count=ledger_res.total_entries,
            active_policy=SecurityPolicyOut.model_validate(active_policy),
            latest_benchmark=(
                BenchmarkRunOut.model_validate(latest_bench) if latest_bench else None
            ),
            recent_preparations=[
                {
                    "id": p.id,
                    "pipeline_id": p.pipeline_id,
                    "risk_level": p.risk_level,
                    "status": p.status,
                    "created_at": p.created_at.isoformat(),
                }
                for p in preps[:5]
            ],
            recent_runs=[
                {
                    "id": r.id,
                    "pipeline_id": r.pipeline_id,
                    "status": r.status,
                    "valid_rows": (r.quality_report_json or {}).get("valid_rows", 0),
                    "rejected_rows": (r.quality_report_json or {}).get("rejected_rows", 0),
                    "created_at": r.created_at.isoformat(),
                }
                for r in runs[:5]
            ],
        )
