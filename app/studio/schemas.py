"""Pipeline Studio API 请求与响应 Pydantic 模型。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.assets.models import SensitivityLevel
from app.studio.contracts import (
    DagEdge,
    DagNode,
    EtlPlan,
    FieldDiffItem,
    GateReport,
)


class DesignSessionCreate(BaseModel):
    """发起 LangGraph ETL 设计会话请求。"""

    pipeline_name: str = Field(min_length=1, max_length=128)
    user_prompt: str = Field(min_length=3, max_length=4000)
    source_connection_id: int = Field(gt=0)
    target_connection_id: int = Field(gt=0)
    source_profile_ids: list[int] = Field(min_length=1)
    target_profile_id: int | None = Field(default=None, gt=0)
    schedule_cron: str = Field(default="0 */1 * * *", max_length=64)
    pipeline_id: int | None = Field(default=None, gt=0)


class DesignSessionResume(BaseModel):
    """从 LangGraph Checkpoint 中断恢复继续执行。"""

    answers: dict[str, Any] = Field(default_factory=dict)


class DesignSessionValidateRequest(BaseModel):
    """手工调整 EtlPlan 或 HOCON 后重新执行确定性门禁校验。"""

    etl_plan: EtlPlan | None = None
    hocon_config: str | None = None


class FreezeVersionRequest(BaseModel):
    """冻结当前会话方案为不可变 PipelineVersion 的请求。"""

    pipeline_code: str | None = Field(default=None, min_length=1, max_length=128)
    pipeline_name: str | None = Field(default=None, min_length=1, max_length=128)
    schedule_cron: str | None = Field(default=None, max_length=64)


class DesignMessageOut(BaseModel):
    """会话消息输出。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    role: str
    content: str
    payload_json: dict[str, Any] | None = None
    created_at: datetime


class DesignSessionOut(BaseModel):
    """设计会话完整视图。"""

    id: int
    project_id: int
    pipeline_id: int | None
    thread_id: str
    status: str
    user_prompt: str
    source_connection_id: int
    target_connection_id: int
    source_profile_ids: list[int]
    target_profile_id: int | None
    pending_interrupt: dict[str, Any] | None = None
    current_plan: dict[str, Any] | None = None
    current_hocon: str | None = None
    gate_report: GateReport | None = None
    dry_run_report: dict[str, Any] | None = None
    field_diff: list[FieldDiffItem] = Field(default_factory=list)
    repair_history: list[dict[str, Any]] = Field(default_factory=list)
    messages: list[DesignMessageOut] = Field(default_factory=list)
    created_by: int
    created_at: datetime
    updated_at: datetime


class PipelineOut(BaseModel):
    """Pipeline 主信息视图。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    code: str
    name: str
    description: str
    source_connection_id: int
    target_connection_id: int
    status: str
    latest_version_no: int
    created_by: int
    created_at: datetime
    updated_at: datetime


class PipelineVersionOut(BaseModel):
    """不可变 Pipeline 版本制品输出。"""

    id: int
    project_id: int
    pipeline_id: int
    session_id: int | None
    version_no: int
    artifact_sha256: str
    etl_plan: dict[str, Any]
    hocon_config: str
    quality_contract: dict[str, Any]
    supervision_contract: dict[str, Any]
    gate_report: dict[str, Any]
    field_diff: list[dict[str, Any]]
    dag_nodes: list[DagNode]
    dag_edges: list[DagEdge]
    schedule_cron: str
    max_sensitivity_level: SensitivityLevel
    is_frozen: bool
    frozen_by: int
    frozen_at: datetime


class VersionDiffOut(BaseModel):
    """两个不可变 Pipeline 版本之间的结构化 Diff。"""

    pipeline_id: int
    from_version_no: int
    to_version_no: int
    from_sha256: str
    to_sha256: str
    added_fields: list[str]
    removed_fields: list[str]
    changed_fields: list[dict[str, Any]]
    quality_contract_changed: bool
    supervision_contract_changed: bool
    hocon_unified_diff: list[str]
