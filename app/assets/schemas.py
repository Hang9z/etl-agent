"""数据源连接与元数据探查 Pydantic 模型。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.assets.models import SensitivityLevel, SourceType


class ConnectionCreate(BaseModel):
    """新增数据源连接请求（凭据单独传 secret 字段，服务端立即加密托管）。"""

    name: str = Field(min_length=1, max_length=128)
    source_type: SourceType
    config: dict[str, Any] = Field(default_factory=dict)
    secret: str | None = Field(default=None, max_length=2048)
    description: str = Field(default="", max_length=512)


class ConnectionOut(BaseModel):
    """数据源连接响应（严禁包含 secret_ref 与明文凭据）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    name: str
    source_type: SourceType
    config: dict[str, Any]
    has_secret: bool
    description: str
    created_by: int
    created_at: datetime


class ConnectionTestOut(BaseModel):
    """连通性测试响应。"""

    connection_id: int
    ok: bool
    message: str


class ProfileRequest(BaseModel):
    """只读元数据探查请求。"""

    asset_name: str = Field(min_length=1, max_length=256)
    sample_limit: int = Field(default=20, ge=1, le=50)


class ColumnSchemaItem(BaseModel):
    """探查得到的单列结构与敏感分级。"""

    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool
    sensitivity_level: SensitivityLevel
    pii_tag: str | None = None


class ProfileOut(BaseModel):
    """元数据探查结果（仅包含脱敏后样本）。"""

    id: int
    project_id: int
    connection_id: int
    asset_name: str
    schema_columns: list[ColumnSchemaItem]
    approx_row_count: int
    masked_samples: list[dict[str, Any]]
    profiled_at: datetime


class SecretRotateRequest(BaseModel):
    """操作员凭据轮转请求（服务端立即加密更新 secret_ref 并签名记账）。"""

    new_secret: str = Field(min_length=1, max_length=2048)
    reason: str = Field(default="操作员定期轮转数据源凭据", max_length=512)


class SecretRotateOut(BaseModel):
    """凭据轮转结果响应（零明文）。"""

    connection_id: int
    rotated: bool
    ledger_seq_no: int
    message: str
