"""安全策略版本库与 Benchmark 评测运行记录 ORM 模型。"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import ControlPlaneBase, JSONVariant


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SecurityPolicy(ControlPlaneBase):
    """项目级受控进化安全策略版本表。"""

    __tablename__ = "security_policies"
    __table_args__ = (
        UniqueConstraint("project_id", "policy_version", name="uq_proj_policy_ver"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    max_reject_ratio_cap: Mapped[float] = mapped_column(Float, nullable=False, default=0.20)
    require_dual_approval_in_prod: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    require_pii_masking: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    block_ddl_dml: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    allow_dev_auto_approve: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    rationale: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_by: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class BenchmarkRun(ControlPlaneBase):
    """分层 Benchmark（L0/L1/L2）自动化评测历史记录。"""

    __tablename__ = "benchmark_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    dataset_version: Mapped[str] = mapped_column(String(32), nullable=False)
    layers_json: Mapped[list[str]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    total_cases: Mapped[int] = mapped_column(Integer, nullable=False)
    passed_cases: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_cases: Mapped[int] = mapped_column(Integer, nullable=False)
    overall_accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    p0_p1_block_rate: Mapped[float] = mapped_column(Float, nullable=False)
    layer_breakdown_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    case_results_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    triggered_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
