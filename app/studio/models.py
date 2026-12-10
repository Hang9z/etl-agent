"""Pipeline Studio ORM 模型：Pipeline、设计会话、对话消息与不可变版本。"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import ControlPlaneBase, JSONVariant


class PipelineStatus(StrEnum):
    """Pipeline 生命周期状态。"""

    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class DesignSessionStatus(StrEnum):
    """LangGraph 设计会话状态。"""

    RUNNING = "running"
    INTERRUPTED = "interrupted"
    GATE_FAILED = "gate_failed"
    READY_TO_FREEZE = "ready_to_freeze"
    FROZEN = "frozen"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Pipeline(ControlPlaneBase):
    """ETL 数据集成流水线主实体。"""

    __tablename__ = "pipelines"
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_project_pipeline_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    source_connection_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("data_connections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_connection_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("data_connections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=PipelineStatus.DRAFT.value
    )
    latest_version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class DesignSession(ControlPlaneBase):
    """LangGraph ETL 编排设计会话（记录 Checkpoint thread_id 与中间方案）。"""

    __tablename__ = "design_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    pipeline_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("pipelines.id", ondelete="SET NULL"),
        nullable=True,
    )
    thread_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=DesignSessionStatus.RUNNING.value
    )
    user_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    source_connection_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("data_connections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_connection_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("data_connections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_profile_ids_json: Mapped[list[int]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    target_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pending_interrupt_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONVariant, nullable=True
    )
    current_plan_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONVariant, nullable=True
    )
    current_hocon: Mapped[str | None] = mapped_column(Text, nullable=True)
    gate_report_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONVariant, nullable=True
    )
    dry_run_report_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONVariant, nullable=True
    )
    field_diff_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    repair_history_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class DesignMessage(ControlPlaneBase):
    """设计会话自然语言交互记录（三层状态隔离中的 Conversation State）。"""

    __tablename__ = "design_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("design_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSONVariant, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PipelineVersion(ControlPlaneBase):
    """冻结后的不可变 Pipeline 制品版本（SHA256 摘要锁定）。"""

    __tablename__ = "pipeline_versions"
    __table_args__ = (
        UniqueConstraint(
            "pipeline_id", "version_no", name="uq_pipeline_version_number"
        ),
    )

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
    session_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("design_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    etl_plan_json: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    hocon_config: Mapped[str] = mapped_column(Text, nullable=False)
    quality_contract_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False
    )
    supervision_contract_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False
    )
    gate_report_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False
    )
    field_diff_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    dag_json: Mapped[dict[str, Any]] = mapped_column(JSONVariant, nullable=False)
    schedule_cron: Mapped[str] = mapped_column(String(64), nullable=False)
    max_sensitivity_level: Mapped[str] = mapped_column(String(32), nullable=False)
    is_frozen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    frozen_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    frozen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class PipelineWatermark(ControlPlaneBase):
    """增量同步水位线持久化表（记录每次成功执行后的最新水位线断点）。"""

    __tablename__ = "pipeline_watermarks"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "pipeline_id", name="uq_project_pipeline_watermark"
        ),
    )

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
    watermark_column: Mapped[str] = mapped_column(String(128), nullable=False)
    last_watermark_value: Mapped[str] = mapped_column(String(256), nullable=False)
    last_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
