"""数据源连接与元数据探查仓储层。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.models import DataConnection, MetadataProfile


class AssetsRepository:
    """封装 DataConnection 与 MetadataProfile 的 CRUD。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_connection(
        self, project_id: int, connection_id: int
    ) -> DataConnection | None:
        return await self._session.scalar(
            select(DataConnection).where(
                DataConnection.project_id == project_id,
                DataConnection.id == connection_id,
            )
        )

    async def get_connection_by_name(
        self, project_id: int, name: str
    ) -> DataConnection | None:
        return await self._session.scalar(
            select(DataConnection).where(
                DataConnection.project_id == project_id,
                DataConnection.name == name,
            )
        )

    async def list_connections(self, project_id: int) -> list[DataConnection]:
        res = await self._session.scalars(
            select(DataConnection)
            .where(DataConnection.project_id == project_id)
            .order_by(DataConnection.id)
        )
        return list(res.all())

    async def create_connection(self, conn: DataConnection) -> DataConnection:
        self._session.add(conn)
        await self._session.flush()
        return conn

    async def delete_connection(self, conn: DataConnection) -> None:
        await self._session.delete(conn)
        await self._session.flush()

    async def create_profile(self, profile: MetadataProfile) -> MetadataProfile:
        self._session.add(profile)
        await self._session.flush()
        return profile

    async def get_profile(
        self, project_id: int, profile_id: int
    ) -> MetadataProfile | None:
        return await self._session.scalar(
            select(MetadataProfile).where(
                MetadataProfile.project_id == project_id,
                MetadataProfile.id == profile_id,
            )
        )

    async def list_profiles(self, project_id: int) -> list[MetadataProfile]:
        res = await self._session.scalars(
            select(MetadataProfile)
            .where(MetadataProfile.project_id == project_id)
            .order_by(MetadataProfile.id.desc())
        )
        return list(res.all())
