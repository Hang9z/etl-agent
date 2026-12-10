"""异构数据源只读连接测试与元数据探查器（数据库 / 文件 / REST API）。"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.assets.errors import AssetIntrospectionError
from app.assets.masking import classify_column_sensitivity, mask_sample_rows
from app.assets.models import SourceType
from app.shared.config.app_config import ROOT_DIR


@dataclass(slots=True)
class ProfileResult:
    """只读元数据探查返回结果（样本已脱敏）。"""

    asset_name: str
    schema: list[dict[str, Any]]
    approx_row_count: int
    masked_samples: list[dict[str, Any]]


def _build_schema_and_mask(
    col_defs: list[dict[str, Any]],
    raw_rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    col_tags: dict[str, str | None] = {}
    enriched_schema: list[dict[str, Any]] = []

    for col in col_defs:
        col_name = col["name"]
        col_samples = [r.get(col_name) for r in raw_rows]
        level, pii_tag = classify_column_sensitivity(col_name, col_samples)
        col_tags[col_name] = pii_tag
        enriched_schema.append(
            {
                "name": col_name,
                "data_type": col["data_type"],
                "nullable": bool(col.get("nullable", True)),
                "is_primary_key": bool(col.get("is_primary_key", False)),
                "sensitivity_level": level.value,
                "pii_tag": pii_tag,
            }
        )

    masked_samples = mask_sample_rows(raw_rows, col_tags)
    return enriched_schema, masked_samples


class BaseIntrospector(ABC):
    """只读探查抽象基类。"""

    @abstractmethod
    async def test_connection(self) -> tuple[bool, str]:
        ...

    @abstractmethod
    async def list_assets(self) -> list[str]:
        ...

    @abstractmethod
    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        ...


class DatabaseIntrospector(BaseIntrospector):
    """关系型/OLAP 数据库只读探查器（支持 MySQL / Doris / PostgreSQL / SQLite）。"""

    def __init__(
        self,
        source_type: SourceType,
        config: dict[str, Any],
        secret: str | None,
    ) -> None:
        self._source_type = source_type
        self._config = config
        self._secret = secret

    def _build_engine(self) -> AsyncEngine:
        if self._source_type == SourceType.SQLITE:
            db_path = str(self._config.get("database") or self._config.get("path") or "")
            if not db_path:
                raise AssetIntrospectionError(detail="SQLite 连接缺少 database/path 配置")
            resolved = Path(db_path)
            if not resolved.is_absolute():
                resolved = (ROOT_DIR / resolved).resolve()
            return create_async_engine(f"sqlite+aiosqlite:///{resolved}")

        host = str(self._config.get("host") or "")
        port = int(self._config.get("port") or (9030 if self._source_type == SourceType.DORIS else 3306))
        user = str(self._config.get("user") or "")
        database = str(self._config.get("database") or "")
        if not host or not user or not database:
            raise AssetIntrospectionError(detail="数据库连接缺少 host / user / database")

        if self._source_type in (SourceType.MYSQL, SourceType.DORIS):
            driver = "mysql+asyncmy"
        elif self._source_type == SourceType.POSTGRESQL:
            driver = "postgresql+psycopg"
        else:
            raise AssetIntrospectionError(
                detail=f"暂未启用驱动的数据库类型: {self._source_type.value}"
            )

        url = URL.create(
            drivername=driver,
            username=user,
            password=self._secret or "",
            host=host,
            port=port,
            database=database,
        )
        return create_async_engine(url, pool_pre_ping=True)

    @staticmethod
    def _quote_ident(engine: AsyncEngine, ident: str) -> str:
        if not ident or "\x00" in ident:
            raise AssetIntrospectionError(detail=f"非法标识符: {ident}")
        return engine.dialect.identifier_preparer.quote_identifier(ident)

    async def test_connection(self) -> tuple[bool, str]:
        engine = self._build_engine()
        try:
            async with engine.connect() as conn:
                val = (await conn.execute(text("SELECT 1"))).scalar()
            return bool(val == 1), f"{self._source_type.value} 连通性校验成功"
        except Exception as exc:
            return False, f"连接失败: {type(exc).__name__}: {exc}"
        finally:
            await engine.dispose()

    async def list_assets(self) -> list[str]:
        engine = self._build_engine()
        try:
            async with engine.connect() as conn:
                if self._source_type == SourceType.SQLITE:
                    res = await conn.execute(
                        text(
                            "SELECT name FROM sqlite_master "
                            "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                            "ORDER BY name"
                        )
                    )
                    return [str(r[0]) for r in res.fetchall()]
                if self._source_type in (SourceType.MYSQL, SourceType.DORIS):
                    res = await conn.execute(
                        text(
                            "SELECT table_name FROM information_schema.tables "
                            "WHERE table_schema = database() ORDER BY table_name"
                        )
                    )
                    return [str(r[0]) for r in res.fetchall()]
                res = await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' ORDER BY table_name"
                    )
                )
                return [str(r[0]) for r in res.fetchall()]
        except AssetIntrospectionError:
            raise
        except Exception as exc:
            raise AssetIntrospectionError(detail=f"枚举表清单失败: {exc}") from exc
        finally:
            await engine.dispose()

    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        engine = self._build_engine()
        try:
            async with engine.connect() as conn:
                col_defs = await self._read_columns(conn, asset_name)
                if not col_defs:
                    raise AssetIntrospectionError(detail=f"表不存在或无字段: {asset_name}")

                quoted_table = self._quote_ident(engine, asset_name)
                row_count = int(
                    (await conn.execute(text(f"SELECT COUNT(*) FROM {quoted_table}"))).scalar()
                    or 0
                )
                sample_res = await conn.execute(
                    text(f"SELECT * FROM {quoted_table} LIMIT :limit"),
                    {"limit": sample_limit},
                )
                keys = list(sample_res.keys())
                raw_rows = [
                    dict(zip(keys, row, strict=True))
                    for row in sample_res.fetchall()
                ]
            schema, masked_samples = _build_schema_and_mask(col_defs, raw_rows)
            return ProfileResult(
                asset_name=asset_name,
                schema=schema,
                approx_row_count=row_count,
                masked_samples=masked_samples,
            )
        except AssetIntrospectionError:
            raise
        except Exception as exc:
            raise AssetIntrospectionError(detail=f"只读探查失败: {exc}") from exc
        finally:
            await engine.dispose()

    async def _read_columns(self, conn: Any, asset_name: str) -> list[dict[str, Any]]:
        if self._source_type == SourceType.SQLITE:
            ident = self._quote_ident(conn.engine, asset_name)
            res = await conn.execute(text(f"PRAGMA table_info({ident})"))
            return [
                {
                    "name": str(row[1]),
                    "data_type": str(row[2] or "TEXT"),
                    "nullable": row[3] == 0,
                    "is_primary_key": row[5] > 0,
                }
                for row in res.fetchall()
            ]
        if self._source_type in (SourceType.MYSQL, SourceType.DORIS):
            res = await conn.execute(
                text(
                    "SELECT column_name, column_type, is_nullable, column_key "
                    "FROM information_schema.columns "
                    "WHERE table_schema = database() AND table_name = :t "
                    "ORDER BY ordinal_position"
                ),
                {"t": asset_name},
            )
            return [
                {
                    "name": str(row[0]),
                    "data_type": str(row[1]),
                    "nullable": str(row[2]).upper() == "YES",
                    "is_primary_key": str(row[3]).upper() in ("PRI", "UNI"),
                }
                for row in res.fetchall()
            ]
        res = await conn.execute(
            text(
                "SELECT c.column_name, c.data_type, c.is_nullable, "
                "EXISTS ("
                "  SELECT 1 FROM information_schema.table_constraints tc "
                "  JOIN information_schema.key_column_usage kcu "
                "    ON tc.constraint_name = kcu.constraint_name "
                "   AND tc.table_schema = kcu.table_schema "
                "  WHERE tc.constraint_type = 'PRIMARY KEY' "
                "    AND tc.table_schema = c.table_schema "
                "    AND tc.table_name = c.table_name "
                "    AND kcu.column_name = c.column_name"
                ") AS is_pk "
                "FROM information_schema.columns c "
                "WHERE c.table_schema = 'public' AND c.table_name = :t "
                "ORDER BY c.ordinal_position"
            ),
            {"t": asset_name},
        )
        return [
            {
                "name": str(row[0]),
                "data_type": str(row[1]),
                "nullable": str(row[2]).upper() == "YES",
                "is_primary_key": bool(row[3]),
            }
            for row in res.fetchall()
        ]


class FileIntrospector(BaseIntrospector):
    """本地文件数据源探查器（支持 CSV / JSON / Excel / Parquet）。"""

    def __init__(self, source_type: SourceType, config: dict[str, Any]) -> None:
        self._source_type = source_type
        self._config = config

    def _resolve_path(self, asset_override: str | None = None) -> Path:
        raw_path = str(asset_override or self._config.get("path") or "").strip()
        if not raw_path:
            raise AssetIntrospectionError(detail="文件数据源缺少 path 配置")
        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = (ROOT_DIR / candidate).resolve()
        else:
            candidate = candidate.resolve()
        if not candidate.exists() or not candidate.is_file():
            raise AssetIntrospectionError(detail=f"文件不存在: {raw_path}")
        return candidate

    async def test_connection(self) -> tuple[bool, str]:
        try:
            path = self._resolve_path()
            return True, f"文件可读: {path.name}"
        except AssetIntrospectionError as exc:
            return False, exc.detail or "文件不可访问"

    async def list_assets(self) -> list[str]:
        path = self._resolve_path()
        return [path.name]

    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        path = self._resolve_path()
        try:
            if self._source_type == SourceType.CSV:
                df = pd.read_csv(path)
            elif self._source_type == SourceType.JSON:
                df = pd.read_json(path)
            elif self._source_type == SourceType.EXCEL:
                df = pd.read_excel(path)
            elif self._source_type == SourceType.PARQUET:
                df = pd.read_parquet(path)
            else:
                raise AssetIntrospectionError(
                    detail=f"不支持的文件格式: {self._source_type.value}"
                )
        except AssetIntrospectionError:
            raise
        except Exception as exc:
            raise AssetIntrospectionError(detail=f"读取文件失败: {exc}") from exc

        total_rows = len(df)
        sample_df = df.head(sample_limit)
        col_defs = [
            {
                "name": str(col),
                "data_type": str(dtype),
                "nullable": bool(df[col].isna().any()),
                "is_primary_key": False,
            }
            for col, dtype in df.dtypes.items()
        ]
        raw_rows = sample_df.to_dict(orient="records")
        schema, masked_samples = _build_schema_and_mask(col_defs, raw_rows)
        return ProfileResult(
            asset_name=asset_name or path.name,
            schema=schema,
            approx_row_count=total_rows,
            masked_samples=masked_samples,
        )


class RestApiIntrospector(BaseIntrospector):
    """只读 REST API 数据源探查器。"""

    def __init__(self, config: dict[str, Any], secret: str | None) -> None:
        self._url = str(config.get("url") or "").strip()
        self._secret = secret

    def _headers(self) -> dict[str, str]:
        if self._secret:
            return {"Authorization": f"Bearer {self._secret}"}
        return {}

    async def test_connection(self) -> tuple[bool, str]:
        if not self._url:
            return False, "缺少 url 配置"
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(self._url, headers=self._headers())
            return resp.status_code < 400, f"HTTP {resp.status_code}"
        except Exception as exc:
            return False, f"请求失败: {exc}"

    async def list_assets(self) -> list[str]:
        return ["default_endpoint"]

    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        if not self._url:
            raise AssetIntrospectionError(detail="REST API 连接缺少 url")
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(self._url, headers=self._headers())
            if resp.status_code >= 400:
                raise AssetIntrospectionError(
                    detail=f"REST API 返回错误状态码: {resp.status_code}"
                )
            data = resp.json()

        rows = data if isinstance(data, list) else data.get("items", [data])
        raw_rows = [r for r in rows[:sample_limit] if isinstance(r, dict)]
        keys = list(raw_rows[0].keys()) if raw_rows else []
        col_defs = [
            {
                "name": k,
                "data_type": type(raw_rows[0][k]).__name__ if raw_rows else "string",
                "nullable": True,
                "is_primary_key": False,
            }
            for k in keys
        ]
        schema, masked_samples = _build_schema_and_mask(col_defs, raw_rows)
        return ProfileResult(
            asset_name=asset_name,
            schema=schema,
            approx_row_count=len(rows),
            masked_samples=masked_samples,
        )


def create_introspector(
    source_type: SourceType,
    config: dict[str, Any],
    secret: str | None,
) -> BaseIntrospector:
    """根据数据源类型工厂化创建只读探查器。"""
    if source_type in (
        SourceType.MYSQL,
        SourceType.POSTGRESQL,
        SourceType.DORIS,
        SourceType.SQLITE,
        SourceType.CLICKHOUSE,
        SourceType.ORACLE,
    ):
        return DatabaseIntrospector(source_type, config, secret)
    if source_type in (
        SourceType.CSV,
        SourceType.EXCEL,
        SourceType.JSON,
        SourceType.PARQUET,
    ):
        return FileIntrospector(source_type, config)
    if source_type == SourceType.REST_API:
        return RestApiIntrospector(config, secret)
    raise AssetIntrospectionError(detail=f"暂不支持的数据源类型: {source_type.value}")
