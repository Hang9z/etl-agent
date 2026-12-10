"""异构数据源只读连接测试与元数据探查器（数据库 / 文件 / S3-MinIO / REST API）。"""

import io
import re
import xml.etree.ElementTree as ET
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

_SAFE_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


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
        default_ports = {
            SourceType.DORIS: 9030,
            SourceType.POSTGRESQL: 5432,
            SourceType.ORACLE: 1521,
            SourceType.MYSQL: 3306,
        }
        port = int(self._config.get("port") or default_ports.get(self._source_type, 3306))
        user = str(self._config.get("user") or "")
        database = str(self._config.get("database") or self._config.get("service_name") or "")
        if not host or not user or not database:
            raise AssetIntrospectionError(detail="数据库连接缺少 host / user / database")

        if self._source_type in (SourceType.MYSQL, SourceType.DORIS):
            driver = "mysql+asyncmy"
        elif self._source_type == SourceType.POSTGRESQL:
            driver = "postgresql+psycopg"
        elif self._source_type == SourceType.ORACLE:
            driver = "oracle+oracledb"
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
        try:
            return create_async_engine(url, pool_pre_ping=True)
        except ModuleNotFoundError as exc:
            raise AssetIntrospectionError(
                detail=f"缺少 {self._source_type.value} 数据库驱动依赖 ({exc.name})，请安装后重试"
            ) from exc

    @staticmethod
    def _quote_ident(engine: AsyncEngine, ident: str) -> str:
        if not ident or "\x00" in ident:
            raise AssetIntrospectionError(detail=f"非法标识符: {ident}")
        return engine.dialect.identifier_preparer.quote_identifier(ident)

    async def test_connection(self) -> tuple[bool, str]:
        try:
            engine = self._build_engine()
        except AssetIntrospectionError as exc:
            return False, exc.detail or "驱动不可用"
        probe_sql = "SELECT 1 FROM DUAL" if self._source_type == SourceType.ORACLE else "SELECT 1"
        try:
            async with engine.connect() as conn:
                val = (await conn.execute(text(probe_sql))).scalar()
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
                if self._source_type == SourceType.ORACLE:
                    res = await conn.execute(
                        text("SELECT table_name FROM user_tables ORDER BY table_name")
                    )
                    return [str(r[0]) for r in res.fetchall()]
                pg_schema = str(self._config.get("schema") or "public")
                res = await conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :s ORDER BY table_name"
                    ),
                    {"s": pg_schema},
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
                if self._source_type == SourceType.ORACLE:
                    sample_sql = f"SELECT * FROM {quoted_table} FETCH FIRST :limit ROWS ONLY"
                else:
                    sample_sql = f"SELECT * FROM {quoted_table} LIMIT :limit"
                sample_res = await conn.execute(
                    text(sample_sql),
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
        if self._source_type == SourceType.ORACLE:
            res = await conn.execute(
                text(
                    "SELECT utc.column_name, utc.data_type, utc.nullable, "
                    "CASE WHEN EXISTS ("
                    "  SELECT 1 FROM user_constraints uc "
                    "  JOIN user_cons_columns ucc ON uc.constraint_name = ucc.constraint_name "
                    "  WHERE uc.constraint_type = 'P' AND uc.table_name = utc.table_name "
                    "    AND ucc.column_name = utc.column_name"
                    ") THEN 1 ELSE 0 END AS is_pk "
                    "FROM user_tab_columns utc "
                    "WHERE UPPER(utc.table_name) = UPPER(:t) "
                    "ORDER BY utc.column_id"
                ),
                {"t": asset_name},
            )
            return [
                {
                    "name": str(row[0]),
                    "data_type": str(row[1]),
                    "nullable": str(row[2]).upper() == "Y",
                    "is_primary_key": bool(row[3]),
                }
                for row in res.fetchall()
            ]
        pg_schema = str(self._config.get("schema") or "public")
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
                "WHERE c.table_schema = :s AND c.table_name = :t "
                "ORDER BY c.ordinal_position"
            ),
            {"s": pg_schema, "t": asset_name},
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


def _read_dataframe_from_path(source_type: SourceType, path: Path) -> pd.DataFrame:
    if source_type == SourceType.CSV:
        return pd.read_csv(path)
    if source_type == SourceType.JSON:
        return pd.read_json(path)
    if source_type == SourceType.EXCEL:
        return pd.read_excel(path)
    if source_type == SourceType.PARQUET:
        return pd.read_parquet(path)
    raise AssetIntrospectionError(detail=f"不支持的文件格式: {source_type.value}")


def _infer_format_from_name(filename: str) -> SourceType:
    suffix = Path(filename).suffix.lower()
    mapping = {
        ".csv": SourceType.CSV,
        ".json": SourceType.JSON,
        ".jsonl": SourceType.JSON,
        ".xlsx": SourceType.EXCEL,
        ".xls": SourceType.EXCEL,
        ".parquet": SourceType.PARQUET,
    }
    if suffix not in mapping:
        raise AssetIntrospectionError(detail=f"不支持的对象文件扩展名: {filename}")
    return mapping[suffix]


def _read_dataframe_from_bytes(filename: str, content: bytes) -> pd.DataFrame:
    fmt = _infer_format_from_name(filename)
    buf = io.BytesIO(content)
    if fmt == SourceType.CSV:
        return pd.read_csv(buf)
    if fmt == SourceType.JSON:
        return pd.read_json(buf)
    if fmt == SourceType.EXCEL:
        return pd.read_excel(buf)
    return pd.read_parquet(buf)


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

    async def fetch_rows(
        self, asset_name: str | None = None, limit: int | None = None
    ) -> list[dict[str, Any]]:
        path = self._resolve_path()
        try:
            df = _read_dataframe_from_path(self._source_type, path)
        except AssetIntrospectionError:
            raise
        except Exception as exc:
            raise AssetIntrospectionError(detail=f"读取文件失败: {exc}") from exc
        if limit is not None:
            df = df.head(limit)
        clean_df = df.astype(object).where(pd.notnull(df), None)
        return clean_df.to_dict(orient="records")

    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        path = self._resolve_path()
        try:
            df = _read_dataframe_from_path(self._source_type, path)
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


class ClickHouseIntrospector(BaseIntrospector):
    """基于 HTTP 接口的 ClickHouse 只读探查器。"""

    def __init__(
        self,
        config: dict[str, Any],
        secret: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._host = str(config.get("host") or "").strip()
        self._port = int(config.get("port") or 8123)
        self._scheme = str(config.get("scheme") or "http")
        self._database = str(config.get("database") or "default").strip()
        self._user = str(config.get("user") or "default").strip()
        self._secret = secret or ""
        self._transport = transport

    def _safe_name(self, val: str) -> str:
        if not _SAFE_IDENT_RE.match(val):
            raise AssetIntrospectionError(detail=f"非法 ClickHouse 标识符: {val}")
        return val

    def _base_url(self) -> str:
        if not self._host:
            raise AssetIntrospectionError(detail="ClickHouse 连接缺少 host 配置")
        return f"{self._scheme}://{self._host}:{self._port}"

    async def _query_json(self, sql: str) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"trust_env": False, "timeout": 10.0}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        auth = (self._user, self._secret) if self._user else None
        async with httpx.AsyncClient(**kwargs) as client:
            resp = await client.post(
                self._base_url(),
                params={"database": self._database},
                content=sql.encode("utf-8"),
                auth=auth,
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def test_connection(self) -> tuple[bool, str]:
        try:
            payload = await self._query_json("SELECT 1 AS ok FORMAT JSON")
            rows = payload.get("data", [])
            return bool(rows), "clickhouse 连通性校验成功"
        except Exception as exc:
            return False, f"ClickHouse 连接失败: {type(exc).__name__}: {exc}"

    async def list_assets(self) -> list[str]:
        db = self._safe_name(self._database)
        payload = await self._query_json(
            f"SELECT name FROM system.tables WHERE database = '{db}' ORDER BY name FORMAT JSON"
        )
        return [str(r["name"]) for r in payload.get("data", []) if "name" in r]

    async def fetch_rows(
        self, sql_query: str, limit: int | None = None
    ) -> list[dict[str, Any]]:
        clean = sql_query.strip().rstrip(";")
        bounded = f"SELECT * FROM ({clean}) LIMIT {limit}" if limit else clean
        payload = await self._query_json(f"{bounded} FORMAT JSON")
        return [dict(r) for r in payload.get("data", [])]

    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        db = self._safe_name(self._database)
        tbl = self._safe_name(asset_name)
        cols_res = await self._query_json(
            "SELECT name, type, is_in_primary_key "
            f"FROM system.columns WHERE database = '{db}' AND table = '{tbl}' "
            "ORDER BY position FORMAT JSON"
        )
        col_rows = cols_res.get("data", [])
        if not col_rows:
            raise AssetIntrospectionError(detail=f"ClickHouse 表不存在或无字段: {asset_name}")
        col_defs = [
            {
                "name": str(c["name"]),
                "data_type": str(c["type"]),
                "nullable": "Nullable" in str(c["type"]),
                "is_primary_key": bool(c.get("is_in_primary_key", 0)),
            }
            for c in col_rows
        ]
        cnt_res = await self._query_json(
            f"SELECT count() AS cnt FROM `{db}`.`{tbl}` FORMAT JSON"
        )
        row_count = int((cnt_res.get("data") or [{}])[0].get("cnt", 0))
        sample_res = await self._query_json(
            f"SELECT * FROM `{db}`.`{tbl}` LIMIT {int(sample_limit)} FORMAT JSON"
        )
        raw_rows = [dict(r) for r in sample_res.get("data", [])]
        schema, masked_samples = _build_schema_and_mask(col_defs, raw_rows)
        return ProfileResult(
            asset_name=asset_name,
            schema=schema,
            approx_row_count=row_count,
            masked_samples=masked_samples,
        )


class S3MinioIntrospector(BaseIntrospector):
    """S3 / MinIO 对象存储只读探查器（支持 HTTP S3 端点与本地目录映射模式）。"""

    _SUPPORTED_EXTS = {".csv", ".json", ".jsonl", ".parquet", ".xlsx", ".xls"}

    def __init__(
        self,
        config: dict[str, Any],
        secret: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = str(config.get("endpoint_url") or config.get("endpoint") or "").strip().rstrip("/")
        self._bucket = str(config.get("bucket") or "").strip()
        self._prefix = str(config.get("prefix") or "").strip().lstrip("/")
        self._local_root = str(config.get("local_root") or config.get("path") or "").strip()
        self._access_key = str(config.get("access_key") or config.get("user") or "").strip()
        self._secret = secret or ""
        self._transport = transport

    def _resolve_local_dir(self) -> Path:
        raw = Path(self._local_root)
        resolved = (ROOT_DIR / raw).resolve() if not raw.is_absolute() else raw.resolve()
        if not resolved.exists() or not resolved.is_dir():
            raise AssetIntrospectionError(detail=f"S3/MinIO 本地映射目录不存在: {self._local_root}")
        return resolved

    def _http_headers(self) -> dict[str, str]:
        if self._secret and self._access_key:
            return {"X-Amz-Access-Key": self._access_key, "Authorization": f"Bearer {self._secret}"}
        if self._secret:
            return {"Authorization": f"Bearer {self._secret}"}
        return {}

    def _client(self) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {"trust_env": False, "timeout": 10.0}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def test_connection(self) -> tuple[bool, str]:
        if self._local_root:
            try:
                d = self._resolve_local_dir()
                return True, f"MinIO/S3 本地映射目录可用: {d.name}"
            except AssetIntrospectionError as exc:
                return False, exc.detail or "目录不可访问"
        if not self._endpoint or not self._bucket:
            return False, "缺少 endpoint_url / bucket 或 local_root 配置"
        try:
            async with self._client() as client:
                resp = await client.get(
                    f"{self._endpoint}/{self._bucket}",
                    params={"list-type": "2", "max-keys": "1"},
                    headers=self._http_headers(),
                )
            return resp.status_code < 400, f"S3/MinIO HTTP {resp.status_code}"
        except Exception as exc:
            return False, f"S3/MinIO 连接失败: {exc}"

    async def list_assets(self) -> list[str]:
        if self._local_root:
            root = self._resolve_local_dir()
            items: list[str] = []
            for fp in sorted(root.rglob("*")):
                if fp.is_file() and fp.suffix.lower() in self._SUPPORTED_EXTS:
                    rel = fp.relative_to(root).as_posix()
                    if not self._prefix or rel.startswith(self._prefix):
                        items.append(rel)
            return items

        if not self._endpoint or not self._bucket:
            raise AssetIntrospectionError(detail="S3/MinIO 缺少 endpoint_url 或 bucket")
        async with self._client() as client:
            resp = await client.get(
                f"{self._endpoint}/{self._bucket}",
                params={"list-type": "2", "prefix": self._prefix},
                headers=self._http_headers(),
            )
            if resp.status_code >= 400:
                raise AssetIntrospectionError(detail=f"列举 S3 对象失败: HTTP {resp.status_code}")
        root_xml = ET.fromstring(resp.text)
        keys = [
            elem.text.strip()
            for elem in root_xml.iter()
            if elem.tag.endswith("Key") and elem.text
        ]
        return [k for k in keys if Path(k).suffix.lower() in self._SUPPORTED_EXTS]

    async def _load_object_df(self, asset_name: str) -> pd.DataFrame:
        clean_key = asset_name.lstrip("/")
        if self._local_root:
            root = self._resolve_local_dir()
            target = (root / clean_key).resolve()
            if not target.exists() or not target.is_file() or root not in target.parents:
                raise AssetIntrospectionError(detail=f"S3 对象不存在: {asset_name}")
            return _read_dataframe_from_path(_infer_format_from_name(target.name), target)

        if not self._endpoint or not self._bucket:
            raise AssetIntrospectionError(detail="S3/MinIO 缺少 endpoint_url 或 bucket")
        async with self._client() as client:
            resp = await client.get(
                f"{self._endpoint}/{self._bucket}/{clean_key}",
                headers=self._http_headers(),
            )
            if resp.status_code >= 400:
                raise AssetIntrospectionError(detail=f"读取 S3 对象失败: HTTP {resp.status_code}")
            return _read_dataframe_from_bytes(clean_key, resp.content)

    async def fetch_rows(
        self, asset_name: str, limit: int | None = None
    ) -> list[dict[str, Any]]:
        df = await self._load_object_df(asset_name)
        if limit is not None:
            df = df.head(limit)
        clean_df = df.astype(object).where(pd.notnull(df), None)
        return clean_df.to_dict(orient="records")

    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        df = await self._load_object_df(asset_name)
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
            asset_name=asset_name,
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

    async def fetch_rows(self, limit: int | None = None) -> list[dict[str, Any]]:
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
        dict_rows = [r for r in rows if isinstance(r, dict)]
        return dict_rows[:limit] if limit is not None else dict_rows

    async def profile_asset(
        self, asset_name: str, sample_limit: int = 20
    ) -> ProfileResult:
        all_rows = await self.fetch_rows()
        raw_rows = all_rows[:sample_limit]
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
            approx_row_count=len(all_rows),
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
        SourceType.ORACLE,
    ):
        return DatabaseIntrospector(source_type, config, secret)
    if source_type == SourceType.CLICKHOUSE:
        return ClickHouseIntrospector(config, secret)
    if source_type in (
        SourceType.CSV,
        SourceType.EXCEL,
        SourceType.JSON,
        SourceType.PARQUET,
    ):
        return FileIntrospector(source_type, config)
    if source_type == SourceType.S3:
        return S3MinioIntrospector(config, secret)
    if source_type == SourceType.REST_API:
        return RestApiIntrospector(config, secret)
    raise AssetIntrospectionError(detail=f"暂不支持的数据源类型: {source_type.value}")
