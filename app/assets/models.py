"""数据源连接与只读脱敏元数据探查 ORM 模型。"""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database.base import ControlPlaneBase, JSONVariant


class SourceType(StrEnum):
    """支持的异构数据源类型。"""

    MYSQL = "mysql"
    POSTGRESQL = "postgresql"
    DORIS = "doris"
    CLICKHOUSE = "clickhouse"
    ORACLE = "oracle"
    SQLITE = "sqlite"
    CSV = "csv"
    EXCEL = "excel"
    JSON = "json"
    PARQUET = "parquet"
    S3 = "s3"
    REST_API = "rest_api"


class SensitivityLevel(StrEnum):
    """字段数据敏感度四级分类。"""

    L1_PUBLIC = "L1_PUBLIC"
    L2_INTERNAL = "L2_INTERNAL"
    L3_CONFIDENTIAL = "L3_CONFIDENTIAL"
    L4_RESTRICTED = "L4_RESTRICTED"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class DataConnection(ControlPlaneBase):
    """项目级受管数据源连接表（绝不存储明文密码）。"""

    __tablename__ = "data_connections"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_project_connection_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, nullable=False, default=dict
    )
    secret_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )


class MetadataProfile(ControlPlaneBase):
    """只读探查生成的表/文件元数据与脱敏样例快照表。"""

    __tablename__ = "metadata_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    connection_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("data_connections.id", ondelete="CASCADE"),
        nullable=False,
    )
    asset_name: Mapped[str] = mapped_column(String(256), nullable=False)
    schema_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    approx_row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    masked_samples_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant, nullable=False, default=list
    )
    profiled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
