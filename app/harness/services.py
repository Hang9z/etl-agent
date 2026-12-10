"""Agent Harness 安全执行协议编排服务（Prepare -> Approve -> Commit、四眼 SoD、Outbox 与证据账本）。"""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.harness.broker import ToolBroker
from app.harness.capability import CapabilityIssuerVerifier
from app.harness.errors import (
    HarnessStateError,
    IntegrityTamperError,
    PolicyDeniedError,
    SoDViolationError,
)
from app.harness.ledger import EvidenceLedgerService
from app.harness.models import (
    ApprovalDecision,
    ApprovalSlot,
    ExecutionRun,
    ExecutionStatus,
    OutboxEvent,
    OutboxStatus,
    Preparation,
    PreparationStatus,
    RiskLevel,
)
from app.harness.pdp import PolicyDecisionPoint
from app.harness.repositories import HarnessRepository
from app.harness.schemas import (
    ApprovalDecisionRequest,
    ApprovalSlotOut,
    BrokerConsumeOut,
    BrokerConsumeRequest,
    CommitPreparationRequest,
    CommitResultOut,
    EvidenceLedgerEntryOut,
    ExecutionRunOut,
    LedgerVerifyOut,
    OutboxEventOut,
    PreparationCreate,
    PreparationOut,
    PublicKeyOut,
)
from app.iam.errors import ForbiddenError, NotFoundError
from app.iam.models import User
from app.iam.repositories import IAMRepository
from app.shared.security.auth import Ed25519KeyPair
from app.studio.compiler import compute_artifact_sha256
from app.studio.contracts import EtlPlan
from app.studio.models import PipelineVersion
from app.studio.repositories import StudioRepository


def _ensure_utc(dt: datetime) -> datetime:
    """兼容 SQLite 返回的无时区 datetime，统一转为 UTC aware datetime。"""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _compute_input_fingerprint(
    *,
    project_id: int,
    environment: str,
    pipeline_version_id: int,
    artifact_sha256: str,
    tool_intent: str,
    resource_scope: dict[str, Any],
    budget: dict[str, Any],
    rollback_plan: dict[str, Any],
) -> str:
    payload = {
        "project_id": project_id,
        "environment": environment,
        "pipeline_version_id": pipeline_version_id,
        "artifact_sha256": artifact_sha256,
        "tool_intent": tool_intent,
        "resource_scope": resource_scope,
        "budget": budget,
        "rollback_plan": rollback_plan,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _to_prep_out(
    prep: Preparation, slots: list[ApprovalSlot]
) -> PreparationOut:
    return PreparationOut(
        id=prep.id,
        project_id=prep.project_id,
        pipeline_id=prep.pipeline_id,
        pipeline_version_id=prep.pipeline_version_id,
        tool_intent=prep.tool_intent,
        environment=prep.environment,
        risk_level=RiskLevel(prep.risk_level),
        policy_decision=prep.policy_decision,
        policy_reason=prep.policy_reason,
        policy_rules=list(prep.policy_rules_json or []),
        artifact_sha256=prep.artifact_sha256,
        input_fingerprint_sha256=prep.input_fingerprint_sha256,
        max_sensitivity_level=prep.max_sensitivity_level,
        resource_scope=dict(prep.resource_scope_json or {}),
        impact_analysis=dict(prep.impact_analysis_json or {}),
        budget=dict(prep.budget_json or {}),
        rollback_plan=dict(prep.rollback_plan_json or {}),
        status=PreparationStatus(prep.status),
        requested_by=prep.requested_by,
        expires_at=_ensure_utc(prep.expires_at),
        created_at=_ensure_utc(prep.created_at),
        updated_at=_ensure_utc(prep.updated_at),
        approval_slots=[ApprovalSlotOut.model_validate(s) for s in slots],
    )


def _verify_version_integrity(version: PipelineVersion) -> tuple[EtlPlan, bool]:
    plan = EtlPlan.model_validate(version.etl_plan_json)
    recomputed = compute_artifact_sha256(plan, version.hocon_config)
    return plan, bool(version.is_frozen and recomputed == version.artifact_sha256)


class HarnessService:
    """Agent Harness 核心协议与审计存证服务。"""

    def __init__(self, session: AsyncSession, ed25519: Ed25519KeyPair) -> None:
        self._session = session
        self._ed25519 = ed25519
        self._iam = IAMRepository(session)
        self._studio = StudioRepository(session)
        self._repo = HarnessRepository(session)
        self._capability = CapabilityIssuerVerifier(ed25519)
        self._broker = ToolBroker(session, self._capability)
        self._ledger = EvidenceLedgerService(session, ed25519)

    async def prepare(
        self,
        project_id: int,
        payload: PreparationCreate,
        *,
        user: User,
    ) -> PreparationOut:
        project = await self._iam.get_project_by_id(project_id)
        if project is None:
            raise NotFoundError(detail=f"项目不存在: {project_id}")

        version = await self._studio.get_version_by_id(
            project_id, payload.pipeline_version_id
        )
        if version is None:
            raise NotFoundError(
                detail=f"PipelineVersion 不存在: {payload.pipeline_version_id}"
            )

        plan, integrity_ok = _verify_version_integrity(version)
        gate_passed = bool((version.gate_report_json or {}).get("passed"))

        resource_scope = {
            "source_connection_id": plan.source_connection_id,
            "target_connection_id": plan.target_connection_id,
            "source_tables": list(plan.source_tables),
            "target_table": plan.target_table,
            "shadow_table": plan.shadow_table,
            "error_table": plan.quality_contract.error_table,
            "write_mode": plan.write_mode.value,
        }
        impact_analysis = {
            "sync_mode": plan.sync_mode.value,
            "primary_keys": list(plan.primary_keys),
            "mapped_column_count": len(plan.field_mappings),
            "quality_rule_count": len(plan.quality_contract.rules),
            "atomic_shadow_swap": plan.write_mode.value == "shadow_swap",
        }
        budget = dict(version.supervision_contract_json or {})

        if payload.rollback_plan is not None:
            rollback_plan = dict(payload.rollback_plan)
        else:
            rollback_plan = {
                "strategy": "cleanup_shadow_table_preserve_target",
                "shadow_table": plan.shadow_table,
                "target_table": plan.target_table,
                "error_table": plan.quality_contract.error_table,
            }

        decision = PolicyDecisionPoint.evaluate(
            tool_intent=payload.tool_intent.value,
            environment=project.environment,
            max_sensitivity_level=version.max_sensitivity_level,
            artifact_integrity_ok=integrity_ok,
            gate_passed=gate_passed,
            has_rollback_plan=bool(rollback_plan),
        )

        if decision.decision == "deny":
            # P0 阻断必须持久化审计记录后再抛出 403，确保事后审计可追溯
            await self._ledger.append(
                project_id=project_id,
                event_type="POLICY_DENIED",
                actor_id=user.id,
                actor_username=user.username,
                resource_type="pipeline_version",
                resource_id=str(version.id),
                artifact_sha256=version.artifact_sha256,
                payload_json={
                    "tool_intent": payload.tool_intent.value,
                    "risk_level": decision.risk_level.value,
                    "rules_hit": decision.rules_hit,
                    "reason": decision.reason,
                },
            )
            await self._session.commit()
            raise PolicyDeniedError(
                detail=decision.reason,
                extensions={
                    "risk_level": decision.risk_level.value,
                    "rules_hit": decision.rules_hit,
                },
            )

        fingerprint = _compute_input_fingerprint(
            project_id=project_id,
            environment=project.environment,
            pipeline_version_id=version.id,
            artifact_sha256=version.artifact_sha256,
            tool_intent=payload.tool_intent.value,
            resource_scope=resource_scope,
            budget=budget,
            rollback_plan=rollback_plan,
        )

        initial_status = (
            PreparationStatus.APPROVED.value
            if not decision.required_slots
            else PreparationStatus.PENDING_APPROVAL.value
        )
        expires_at = datetime.now(UTC) + timedelta(minutes=payload.ttl_minutes)

        prep = await self._repo.create_preparation(
            Preparation(
                project_id=project_id,
                pipeline_id=version.pipeline_id,
                pipeline_version_id=version.id,
                tool_intent=payload.tool_intent.value,
                environment=project.environment,
                risk_level=decision.risk_level.value,
                policy_decision=decision.decision,
                policy_reason=decision.reason,
                policy_rules_json=decision.rules_hit,
                artifact_sha256=version.artifact_sha256,
                input_fingerprint_sha256=fingerprint,
                max_sensitivity_level=version.max_sensitivity_level,
                resource_scope_json=resource_scope,
                impact_analysis_json=impact_analysis,
                budget_json=budget,
                rollback_plan_json=rollback_plan,
                status=initial_status,
                requested_by=user.id,
                expires_at=expires_at,
            )
        )

        slots: list[ApprovalSlot] = []
        for slot_role in decision.required_slots:
            slot = await self._repo.create_approval_slot(
                ApprovalSlot(
                    preparation_id=prep.id,
                    project_id=project_id,
                    slot_role=slot_role,
                    decision=ApprovalDecision.PENDING.value,
                )
            )
            slots.append(slot)

        await self._ledger.append(
            project_id=project_id,
            event_type="PREPARATION_CREATED",
            actor_id=user.id,
            actor_username=user.username,
            resource_type="preparation",
            resource_id=str(prep.id),
            artifact_sha256=prep.artifact_sha256,
            payload_json={
                "pipeline_version_id": version.id,
                "tool_intent": prep.tool_intent,
                "risk_level": prep.risk_level,
                "policy_decision": prep.policy_decision,
                "required_slots": decision.required_slots,
                "input_fingerprint_sha256": fingerprint,
            },
        )
        await self._session.commit()
        return _to_prep_out(prep, slots)

    async def approve(
        self,
        project_id: int,
        prep_id: int,
        payload: ApprovalDecisionRequest,
        *,
        user: User,
    ) -> PreparationOut:
        prep = await self._repo.get_preparation(project_id, prep_id)
        if prep is None:
            raise NotFoundError(detail=f"准备单不存在: {prep_id}")

        if prep.status != PreparationStatus.PENDING_APPROVAL.value:
            raise HarnessStateError(
                detail=f"准备单当前状态为 {prep.status}，无法执行审批决策"
            )
        if _ensure_utc(prep.expires_at) <= datetime.now(UTC):
            raise HarnessStateError(detail="准备单已过期，请重新发起 Prepare")

        version = await self._studio.get_version_by_id(
            project_id, prep.pipeline_version_id
        )
        if version is None:
            raise NotFoundError(detail="关联的不可变 PipelineVersion 不存在")

        # 强制职责分离规则 1：申请人或版本冻结人严禁自批
        if user.id == prep.requested_by or user.id == version.frozen_by:
            raise SoDViolationError(
                detail="违反四眼职责分离（SoD）：申请人或版本冻结人禁止审批自己提交的变更"
            )

        # 强制职责分离规则 2：用户必须真实持有目标审批槽位对应角色
        member_roles = await self._iam.get_member_roles(project_id, user.id)
        if payload.slot_role not in member_roles:
            raise ForbiddenError(
                detail=f"您未持有审批槽位所需角色 {payload.slot_role}（当前持有 {sorted(member_roles)}）"
            )

        slots = await self._repo.list_approval_slots(prep.id)
        target_slot = next(
            (s for s in slots if s.slot_role == payload.slot_role), None
        )
        if target_slot is None:
            raise HarnessStateError(
                detail=f"准备单 {prep.id} 不包含审批槽位 {payload.slot_role}"
            )
        if target_slot.decision != ApprovalDecision.PENDING.value:
            raise HarnessStateError(
                detail=f"审批槽位 {payload.slot_role} 已完成决策（{target_slot.decision}），禁止重复审批"
            )

        # 强制职责分离规则 3：同一用户禁止兼任同一准备单的多个审批职责槽
        if any(s.decided_by == user.id for s in slots):
            raise SoDViolationError(
                detail="违反四眼原则（SoD）：同一审批人禁止在同一次变更中兼任多个审批职责槽"
            )

        if payload.decision == ApprovalDecision.PENDING:
            raise HarnessStateError(detail="审批决策必须为 approved 或 rejected")

        target_slot.decision = payload.decision.value
        target_slot.decided_by = user.id
        target_slot.comment = payload.comment
        target_slot.decided_at = datetime.now(UTC)

        if payload.decision == ApprovalDecision.REJECTED:
            prep.status = PreparationStatus.REJECTED.value
        elif all(s.decision == ApprovalDecision.APPROVED.value for s in slots):
            prep.status = PreparationStatus.APPROVED.value

        await self._ledger.append(
            project_id=project_id,
            event_type="APPROVAL_RECORDED",
            actor_id=user.id,
            actor_username=user.username,
            resource_type="preparation",
            resource_id=str(prep.id),
            artifact_sha256=prep.artifact_sha256,
            payload_json={
                "slot_role": payload.slot_role,
                "decision": payload.decision.value,
                "comment": payload.comment,
                "preparation_status": prep.status,
            },
        )
        await self._session.commit()
        return _to_prep_out(prep, slots)

    async def commit(
        self,
        project_id: int,
        prep_id: int,
        payload: CommitPreparationRequest,
        *,
        user: User,
    ) -> CommitResultOut:
        prep = await self._repo.get_preparation(project_id, prep_id)
        if prep is None:
            raise NotFoundError(detail=f"准备单不存在: {prep_id}")

        if prep.status != PreparationStatus.APPROVED.value:
            raise HarnessStateError(
                detail=f"准备单当前状态为 {prep.status}，必须先完成全部审批达到 approved 状态"
            )
        if _ensure_utc(prep.expires_at) <= datetime.now(UTC):
            raise HarnessStateError(detail="准备单已过期，拒绝 Commit")

        version = await self._studio.get_version_by_id(
            project_id, prep.pipeline_version_id
        )
        if version is None:
            raise NotFoundError(detail="关联的不可变 PipelineVersion 不存在")

        # 服务端重新校验四眼审批事实
        slots = await self._repo.list_approval_slots(prep.id)
        if any(s.decision != ApprovalDecision.APPROVED.value for s in slots):
            raise HarnessStateError(detail="存在未通过的审批槽位，拒绝 Commit")
        approver_ids = [s.decided_by for s in slots if s.decided_by is not None]
        if len(approver_ids) != len(set(approver_ids)):
            raise SoDViolationError(detail="服务端复核失败：审批人存在重复兼任")
        if prep.requested_by in approver_ids or version.frozen_by in approver_ids:
            raise SoDViolationError(detail="服务端复核失败：检测到申请人/冻结人自批")

        # 服务端重新校验不可变制品与输入指纹
        _, integrity_ok = _verify_version_integrity(version)
        if not integrity_ok or version.artifact_sha256 != prep.artifact_sha256:
            raise IntegrityTamperError(
                detail="Commit 阶段制品 SHA256 复核不匹配，制品疑遭篡改"
            )
        recomputed_fp = _compute_input_fingerprint(
            project_id=prep.project_id,
            environment=prep.environment,
            pipeline_version_id=prep.pipeline_version_id,
            artifact_sha256=prep.artifact_sha256,
            tool_intent=prep.tool_intent,
            resource_scope=prep.resource_scope_json,
            budget=prep.budget_json,
            rollback_plan=prep.rollback_plan_json,
        )
        if recomputed_fp != prep.input_fingerprint_sha256:
            raise IntegrityTamperError(
                detail="Commit 阶段准备单输入指纹复核失败，事实字段疑遭篡改"
            )

        # 签发 Ed25519 短时（5 分钟）单次 Capability 令牌并经 Tool Broker 立即验签入库（或由消费端消费）
        # 注意：为了既满足“Commit 返回单次 Capability 供 Worker/Broker 验证”又演示 Replay Guard：
        # Outbox 携带已签发令牌，ExecutionRun 绑定 capability_jti；如果此处尚未消耗则消费方首次消费，
        # 如果此处经 ToolBroker 消费，则后续任意重放立即被 Replay Guard 拒绝。
        token, claims, exp_dt = self._capability.issue(
            project_id=project_id,
            preparation_id=prep.id,
            pipeline_version_id=version.id,
            tool_intent=prep.tool_intent,
            subject_user_id=user.id,
            environment=prep.environment,
            artifact_sha256=prep.artifact_sha256,
            input_fingerprint_sha256=prep.input_fingerprint_sha256,
        )
        # 经过 Tool Broker 作为唯一授权出口消费建单权限，确保在同一事务中登记 jti 防重放
        await self._broker.verify_and_consume(
            token,
            expected_project_id=project_id,
            expected_tool_intent=prep.tool_intent,
            expected_artifact_sha256=prep.artifact_sha256,
            expected_environment=prep.environment,
            expected_subject_user_id=user.id,
        )

        run = await self._repo.create_execution_run(
            ExecutionRun(
                project_id=project_id,
                pipeline_id=prep.pipeline_id,
                pipeline_version_id=version.id,
                preparation_id=prep.id,
                tool_intent=prep.tool_intent,
                artifact_sha256=prep.artifact_sha256,
                capability_jti=claims.jti,
                status=ExecutionStatus.QUEUED.value,
                triggered_by=user.id,
            )
        )
        outbox = await self._repo.create_outbox_event(
            OutboxEvent(
                project_id=project_id,
                aggregate_type="execution_run",
                aggregate_id=run.id,
                event_type="execution.dispatch",
                payload_json={
                    "execution_run_id": run.id,
                    "preparation_id": prep.id,
                    "pipeline_id": prep.pipeline_id,
                    "pipeline_version_id": version.id,
                    "tool_intent": prep.tool_intent,
                    "artifact_sha256": prep.artifact_sha256,
                    "capability_jti": claims.jti,
                    "capability_token": token,
                    "note": payload.note,
                },
                status=OutboxStatus.PENDING.value,
            )
        )
        prep.status = PreparationStatus.COMMITTED.value

        await self._ledger.append(
            project_id=project_id,
            event_type="EXECUTION_COMMITTED",
            actor_id=user.id,
            actor_username=user.username,
            resource_type="execution_run",
            resource_id=str(run.id),
            artifact_sha256=prep.artifact_sha256,
            payload_json={
                "preparation_id": prep.id,
                "outbox_event_id": outbox.id,
                "capability_jti": claims.jti,
                "note": payload.note,
            },
        )
        await self._session.commit()

        return CommitResultOut(
            preparation=_to_prep_out(prep, slots),
            execution_run=ExecutionRunOut.model_validate(run),
            outbox_event_id=outbox.id,
            capability_jti=claims.jti,
            capability_token=token,
            capability_expires_at=exp_dt,
        )

    async def consume_capability(
        self,
        project_id: int,
        payload: BrokerConsumeRequest,
    ) -> BrokerConsumeOut:
        claims = await self._broker.verify_and_consume(
            payload.capability_token,
            expected_project_id=project_id,
            expected_tool_intent=(
                payload.expected_tool_intent.value
                if payload.expected_tool_intent is not None
                else None
            ),
            expected_artifact_sha256=payload.expected_artifact_sha256,
        )
        await self._session.commit()
        return BrokerConsumeOut(
            consumed=True,
            jti=claims.jti,
            preparation_id=claims.preparation_id,
            tool_intent=claims.tool_intent,
            artifact_sha256=claims.artifact_sha256,
        )

    async def list_preparations(self, project_id: int) -> list[PreparationOut]:
        preps = await self._repo.list_preparations(project_id)
        out: list[PreparationOut] = []
        for prep in preps:
            slots = await self._repo.list_approval_slots(prep.id)
            out.append(_to_prep_out(prep, slots))
        return out

    async def get_preparation(
        self, project_id: int, prep_id: int
    ) -> PreparationOut:
        prep = await self._repo.get_preparation(project_id, prep_id)
        if prep is None:
            raise NotFoundError(detail=f"准备单不存在: {prep_id}")
        slots = await self._repo.list_approval_slots(prep.id)
        return _to_prep_out(prep, slots)

    async def list_runs(self, project_id: int) -> list[ExecutionRunOut]:
        runs = await self._repo.list_execution_runs(project_id)
        return [ExecutionRunOut.model_validate(r) for r in runs]

    async def get_run(self, project_id: int, run_id: int) -> ExecutionRunOut:
        run = await self._repo.get_execution_run(project_id, run_id)
        if run is None:
            raise NotFoundError(detail=f"执行记录不存在: {run_id}")
        return ExecutionRunOut.model_validate(run)

    async def list_outbox(self, project_id: int) -> list[OutboxEventOut]:
        events = await self._repo.list_outbox_events(project_id)
        return [OutboxEventOut.model_validate(ev) for ev in events]

    async def list_ledger(self, project_id: int) -> list[EvidenceLedgerEntryOut]:
        entries = await self._repo.list_ledger_entries(project_id)
        return [EvidenceLedgerEntryOut.model_validate(e) for e in entries]

    async def verify_ledger(self, project_id: int) -> LedgerVerifyOut:
        res = await self._ledger.verify_chain(project_id)
        return LedgerVerifyOut(
            valid=res.valid,
            total_entries=res.total_entries,
            head_hash=res.head_hash,
            broken_at_seq=res.broken_at_seq,
            detail=res.detail,
        )

    def get_public_key(self) -> PublicKeyOut:
        return PublicKeyOut(public_key_pem=self._ed25519.public_key_pem())
