"""Agent Harness 安全内核 ORM 模型：准备单、四眼审批槽、已消费能力、执行记录、Outbox 与防篡改证据账本。"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import ControlPlaneBase, JSONVariant


class RiskLevel(StrEnum):
    """PDP P0-P3 风险评级。"""

    P0_CRITICAL = "P0_CRITICAL"
    P1_HIGH = "P1_HIGH"
    P2_MEDIUM = "P2_MEDIUM"
    P3_LOW = "P3_LOW"


class ToolIntent(StrEnum):
    """受 Harness 管控的副作用工具意图。"""

    PIPELINE_EXECUTE = "pipeline_execute"
    PIPELINE_ROLLBACK = "pipeline_rollback"
    SHADOW_SWAP = "shadow_swap"
    SECRET_ROTATE = "secret_rotate"


class PreparationStatus(StrEnum):
    """Prepare -> Approve -> Commit 准备单状态。"""

    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    COMMITTED = "committed"
    EXPIRED = "expired"


class ApprovalDecision(StrEnum):
    """审批槽位决策状态。"""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ExecutionStatus(StrEnum):
    """数据面受管执行实例状态。"""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    ABORTED = "aborted"
    ROLLED_BACK = "rolled_back"


class OutboxStatus(StrEnum):
    """Transactional Outbox 投递状态。"""

    PENDING = "pending"
    DISPATCHED = "dispatched"
    FAILED = "failed"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Preparation(ControlPlaneBase):
    """Prepare 阶段冻结生成的不可变准备单。"""

    __tablename__ = "preparations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    pipeline_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pipelines.id", ondelete="CASCADE"),
        nullable=False,
    )
    pipeline_version_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pipeline_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tool_intent: Mapped[str] = mapped_column(String(64), nullable=False)
    environment: Mapped[str] = mapped_column(String(32), nullable=False)
    risk_level: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_decision: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_reason: Mapped[str] = mapped_column(String(512), nullable=False)
    policy_rules_json: Mapped[list[str]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_fingerprint_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    max_sensitivity_level: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_scope_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    impact_analysis_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    budget_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    rollback_plan_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=PreparationStatus.PENDING_APPROVAL.value
    )
    requested_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class ApprovalSlot(ControlPlaneBase):
    """具名四眼职责审批槽位（一个准备单内每类职责独立一条记录）。"""

    __tablename__ = "approval_slots"
    __table_args__ = (
        UniqueConstraint("preparation_id", "slot_role", name="uq_prep_slot_role"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    preparation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("preparations.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    slot_role: Mapped[str] = mapped_column(String(32), nullable=False)
    decision: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ApprovalDecision.PENDING.value
    )
    decided_by: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    comment: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ConsumedCapability(ControlPlaneBase):
    """Replay Guard 已消费单次 Capability 令牌防重放表。"""

    __tablename__ = "consumed_capabilities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    preparation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("preparations.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tool_intent: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    consumed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class ExecutionRun(ControlPlaneBase):
    """三层状态隔离中的 Execution State（关联 Preparation 与唯一 Capability jti）。"""

    __tablename__ = "execution_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    pipeline_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pipelines.id", ondelete="CASCADE"),
        nullable=False,
    )
    pipeline_version_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("pipeline_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    preparation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("preparations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tool_intent: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    capability_jti: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ExecutionStatus.QUEUED.value
    )
    seatunnel_job_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    quality_report_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    diagnosis_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONVariant, nullable=True
    )
    triggered_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class OutboxEvent(ControlPlaneBase):
    """Transactional Outbox 事件表，保证与本地业务状态同一事务原子落库。"""

    __tablename__ = "outbox_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_id: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=OutboxStatus.PENDING.value
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class EvidenceLedgerEntry(ControlPlaneBase):
    """防篡改链式哈希 + Ed25519 签名审计证据账本。"""

    __tablename__ = "evidence_ledger"
    __table_args__ = (
        UniqueConstraint("project_id", "seq_no", name="uq_ledger_project_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    seq_no: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_username: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    timestamp_iso: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    block_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    signature: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
