"""Agent Harness API 请求与响应 Pydantic 模型。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.harness.models import (
    ApprovalDecision,
    ExecutionStatus,
    OutboxStatus,
    PreparationStatus,
    RiskLevel,
    ToolIntent,
)


class PreparationCreate(BaseModel):
    """发起 Prepare 阶段准备单请求（不产生外部副作用）。"""

    pipeline_version_id: int = Field(gt=0)
    tool_intent: ToolIntent = ToolIntent.PIPELINE_EXECUTE
    rollback_plan: dict[str, Any] | None = None
    ttl_minutes: int = Field(default=60, ge=1, le=1440)


class ApprovalDecisionRequest(BaseModel):
    """具名四眼审批槽位裁决请求。"""

    slot_role: str = Field(pattern="^(data_checker|security_checker)$")
    decision: ApprovalDecision = ApprovalDecision.APPROVED
    comment: str = Field(default="", max_length=512)


class CommitPreparationRequest(BaseModel):
    """Commit 阶段请求。"""

    note: str = Field(default="", max_length=512)


class BrokerConsumeRequest(BaseModel):
    """通过 Tool Broker 验证并消费 Capability 令牌。"""

    capability_token: str = Field(min_length=10)
    expected_tool_intent: ToolIntent | None = None
    expected_artifact_sha256: str | None = None


class ApprovalSlotOut(BaseModel):
    """审批槽位响应视图。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    preparation_id: int
    slot_role: str
    decision: str
    decided_by: int | None
    comment: str
    decided_at: datetime | None


class PreparationOut(BaseModel):
    """Preparation 准备单完整视图。"""

    id: int
    project_id: int
    pipeline_id: int
    pipeline_version_id: int
    tool_intent: str
    environment: str
    risk_level: RiskLevel
    policy_decision: str
    policy_reason: str
    policy_rules: list[str]
    artifact_sha256: str
    input_fingerprint_sha256: str
    max_sensitivity_level: str
    resource_scope: dict[str, Any]
    impact_analysis: dict[str, Any]
    budget: dict[str, Any]
    rollback_plan: dict[str, Any]
    status: PreparationStatus
    requested_by: int
    expires_at: datetime
    created_at: datetime
    updated_at: datetime
    approval_slots: list[ApprovalSlotOut] = Field(default_factory=list)


class ExecutionRunOut(BaseModel):
    """受管执行实例视图。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    pipeline_id: int
    pipeline_version_id: int
    preparation_id: int
    tool_intent: str
    artifact_sha256: str
    capability_jti: str
    status: ExecutionStatus
    seatunnel_job_id: str | None
    metrics_json: dict[str, Any]
    quality_report_json: dict[str, Any]
    diagnosis_json: dict[str, Any] | None
    triggered_by: int
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class CommitResultOut(BaseModel):
    """Commit 原子提交响应（含 ExecutionRun、Outbox ID 与单次 Capability）。"""

    preparation: PreparationOut
    execution_run: ExecutionRunOut
    outbox_event_id: int
    capability_jti: str
    capability_token: str
    capability_expires_at: datetime


class BrokerConsumeOut(BaseModel):
    """Tool Broker 消费校验响应。"""

    consumed: bool
    jti: str
    preparation_id: int
    tool_intent: str
    artifact_sha256: str


class OutboxEventOut(BaseModel):
    """Transactional Outbox 事件视图。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    aggregate_type: str
    aggregate_id: int
    event_type: str
    payload_json: dict[str, Any]
    status: OutboxStatus
    retry_count: int
    last_error: str | None
    created_at: datetime
    dispatched_at: datetime | None


class EvidenceLedgerEntryOut(BaseModel):
    """防篡改证据账本单条记录。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    seq_no: int
    event_type: str
    actor_id: int | None
    actor_username: str
    resource_type: str
    resource_id: str
    artifact_sha256: str
    payload_json: dict[str, Any]
    timestamp_iso: str
    prev_hash: str
    block_hash: str
    signature: str
    created_at: datetime


class LedgerVerifyOut(BaseModel):
    """账本链式哈希与 Ed25519 签名验证结果。"""

    valid: bool
    total_entries: int
    head_hash: str
    broken_at_seq: int | None
    detail: str


class PublicKeyOut(BaseModel):
    """平台 Ed25519 公钥（供外部验签与审计）。"""

    algorithm: str = "Ed25519"
    public_key_pem: str
