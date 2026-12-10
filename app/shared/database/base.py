"""控制面关系型数据库声明基类与跨引擎类型兼容定义。"""

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase


class ControlPlaneBase(DeclarativeBase):
    """ETL-Agent 控制面统一 ORM 声明基类。"""


# PostgreSQL 使用 JSONB，SQLite 测试回退普通 JSON
JSONVariant = JSON().with_variant(JSONB(), "postgresql")
