"""数据源连接与只读脱敏探查业务服务。"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.connectors import create_introspector
from app.assets.models import DataConnection, MetadataProfile, SourceType
from app.assets.repositories import AssetsRepository
from app.assets.schemas import (
    ColumnSchemaItem,
    ConnectionCreate,
    ConnectionOut,
    ConnectionTestOut,
    ProfileOut,
    ProfileRequest,
    SecretRotateOut,
    SecretRotateRequest,
)
from app.harness.ledger import EvidenceLedgerService
from app.iam.errors import ConflictError, NotFoundError
from app.iam.models import User
from app.shared.security.auth import Ed25519KeyPair
from app.shared.security.secrets import SecretProvider

_SENSITIVE_CONFIG_KEYS = {"password", "passwd", "secret", "token", "api_key"}


def _sanitize_config(raw: dict[str, Any]) -> dict[str, Any]:
    """剔除意外塞入 config 的敏感键，防止明文落入 config_json。"""
    return {
        k: v for k, v in raw.items() if k.lower() not in _SENSITIVE_CONFIG_KEYS
    }


def _to_connection_out(conn: DataConnection) -> ConnectionOut:
    return ConnectionOut(
        id=conn.id,
        project_id=conn.project_id,
        name=conn.name,
        source_type=SourceType(conn.source_type),
        config=conn.config_json,
        has_secret=bool(conn.secret_ref),
        description=conn.description,
        created_by=conn.created_by,
        created_at=conn.created_at,
    )


def _to_profile_out(profile: MetadataProfile) -> ProfileOut:
    return ProfileOut(
        id=profile.id,
        project_id=profile.project_id,
        connection_id=profile.connection_id,
        asset_name=profile.asset_name,
        schema_columns=[ColumnSchemaItem(**col) for col in profile.schema_json],
        approx_row_count=profile.approx_row_count,
        masked_samples=profile.masked_samples_json,
        profiled_at=profile.profiled_at,
    )


class AssetsService:
    """数据源受管接入、连通性测试与只读脱敏元数据探查服务。"""

    def __init__(
        self,
        session: AsyncSession,
        secret_provider: SecretProvider,
    ) -> None:
        self._session = session
        self._repo = AssetsRepository(session)
        self._secrets = secret_provider

    async def list_connections(self, project_id: int) -> list[ConnectionOut]:
        items = await self._repo.list_connections(project_id)
        return [_to_connection_out(item) for item in items]

    async def create_connection(
        self,
        project_id: int,
        payload: ConnectionCreate,
        *,
        user_id: int,
    ) -> ConnectionOut:
        existing = await self._repo.get_connection_by_name(project_id, payload.name)
        if existing is not None:
            raise ConflictError(detail=f"数据源连接名已存在: {payload.name}")

        secret_value = payload.secret
        if not secret_value:
            for key in _SENSITIVE_CONFIG_KEYS:
                if key in payload.config and payload.config[key]:
                    secret_value = str(payload.config[key])
                    break

        secret_ref: str | None = None
        if secret_value:
            ref_hint = f"projects/{project_id}/connections/{payload.name}"
            secret_ref = await self._secrets.encrypt_or_store(ref_hint, secret_value)

        conn = DataConnection(
            project_id=project_id,
            name=payload.name,
            source_type=payload.source_type.value,
            config_json=_sanitize_config(payload.config),
            secret_ref=secret_ref,
            description=payload.description,
            created_by=user_id,
        )
        await self._repo.create_connection(conn)
        await self._session.commit()
        return _to_connection_out(conn)

    async def delete_connection(self, project_id: int, connection_id: int) -> None:
        conn = await self._repo.get_connection(project_id, connection_id)
        if conn is None:
            raise NotFoundError(detail=f"数据源连接不存在: {connection_id}")
        await self._repo.delete_connection(conn)
        await self._session.commit()

    async def _build_introspector(self, project_id: int, connection_id: int):
        conn = await self._repo.get_connection(project_id, connection_id)
        if conn is None:
            raise NotFoundError(detail=f"数据源连接不存在: {connection_id}")
        secret: str | None = None
        if conn.secret_ref:
            secret = await self._secrets.decrypt_or_fetch(conn.secret_ref)
        return create_introspector(
            SourceType(conn.source_type), conn.config_json, secret
        )

    async def test_connection(
        self, project_id: int, connection_id: int
    ) -> ConnectionTestOut:
        introspector = await self._build_introspector(project_id, connection_id)
        ok, message = await introspector.test_connection()
        return ConnectionTestOut(connection_id=connection_id, ok=ok, message=message)

    async def list_assets(self, project_id: int, connection_id: int) -> list[str]:
        introspector = await self._build_introspector(project_id, connection_id)
        return await introspector.list_assets()

    async def profile_asset(
        self,
        project_id: int,
        connection_id: int,
        payload: ProfileRequest,
    ) -> ProfileOut:
        introspector = await self._build_introspector(project_id, connection_id)
        result = await introspector.profile_asset(
            payload.asset_name, sample_limit=payload.sample_limit
        )
        profile = MetadataProfile(
            project_id=project_id,
            connection_id=connection_id,
            asset_name=result.asset_name,
            schema_json=result.schema,
            approx_row_count=result.approx_row_count,
            masked_samples_json=result.masked_samples,
        )
        await self._repo.create_profile(profile)
        await self._session.commit()
        return _to_profile_out(profile)

    async def list_profiles(self, project_id: int) -> list[ProfileOut]:
        items = await self._repo.list_profiles(project_id)
        return [_to_profile_out(item) for item in items]

    async def get_profile(self, project_id: int, profile_id: int) -> ProfileOut:
        profile = await self._repo.get_profile(project_id, profile_id)
        if profile is None:
            raise NotFoundError(detail=f"元数据探查档案不存在: {profile_id}")
        return _to_profile_out(profile)

    async def rotate_secret(
        self,
        project_id: int,
        connection_id: int,
        payload: SecretRotateRequest,
        *,
        actor: User,
        ed25519: Ed25519KeyPair,
    ) -> SecretRotateOut:
        conn = await self._repo.get_connection(project_id, connection_id)
        if conn is None:
            raise NotFoundError(detail=f"数据源连接不存在: {connection_id}")

        ref_hint = f"projects/{project_id}/connections/{conn.name}"
        conn.secret_ref = await self._secrets.encrypt_or_store(
            ref_hint, payload.new_secret
        )
        ledger = EvidenceLedgerService(self._session, ed25519)
        entry = await ledger.append(
            project_id=project_id,
            event_type="SECRET_ROTATED",
            actor_id=actor.id,
            actor_username=actor.username,
            resource_type="data_connection",
            resource_id=str(conn.id),
            payload_json={
                "connection_name": conn.name,
                "source_type": conn.source_type,
                "reason": payload.reason,
            },
        )
        await self._session.commit()
        return SecretRotateOut(
            connection_id=conn.id,
            rotated=True,
            ledger_seq_no=entry.seq_no,
            message=f"连接 {conn.name} 凭据已安全轮转并签名存证 (Ledger #{entry.seq_no})",
        )
