"""Pipeline Studio 仓储层：会话、消息、Pipeline 与只读不可变版本管理。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.studio.models import (
    DesignMessage,
    DesignSession,
    Pipeline,
    PipelineVersion,
)


class StudioRepository:
    """封装 Studio 相关表的多租户隔离数据访问。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # --- Pipeline ---
    async def get_pipeline(self, project_id: int, pipeline_id: int) -> Pipeline | None:
        return await self._session.scalar(
            select(Pipeline).where(
                Pipeline.project_id == project_id,
                Pipeline.id == pipeline_id,
            )
        )

    async def get_pipeline_by_code(
        self, project_id: int, code: str
    ) -> Pipeline | None:
        return await self._session.scalar(
            select(Pipeline).where(
                Pipeline.project_id == project_id,
                Pipeline.code == code,
            )
        )

    async def list_pipelines(self, project_id: int) -> list[Pipeline]:
        res = await self._session.scalars(
            select(Pipeline)
            .where(Pipeline.project_id == project_id)
            .order_by(Pipeline.id.desc())
        )
        return list(res.all())

    async def create_pipeline(self, pipeline: Pipeline) -> Pipeline:
        self._session.add(pipeline)
        await self._session.flush()
        return pipeline

    # --- DesignSession & DesignMessage ---
    async def create_design_session(self, ds: DesignSession) -> DesignSession:
        self._session.add(ds)
        await self._session.flush()
        return ds

    async def get_design_session(
        self, project_id: int, session_id: int
    ) -> DesignSession | None:
        return await self._session.scalar(
            select(DesignSession).where(
                DesignSession.project_id == project_id,
                DesignSession.id == session_id,
            )
        )

    async def list_design_sessions(self, project_id: int) -> list[DesignSession]:
        res = await self._session.scalars(
            select(DesignSession)
            .where(DesignSession.project_id == project_id)
            .order_by(DesignSession.id.desc())
        )
        return list(res.all())

    async def add_message(self, msg: DesignMessage) -> DesignMessage:
        self._session.add(msg)
        await self._session.flush()
        return msg

    async def list_messages(self, session_id: int) -> list[DesignMessage]:
        res = await self._session.scalars(
            select(DesignMessage)
            .where(DesignMessage.session_id == session_id)
            .order_by(DesignMessage.id.asc())
        )
        return list(res.all())

    # --- PipelineVersion（不可变：不提供 update 或 delete 方法） ---
    async def create_version(self, version: PipelineVersion) -> PipelineVersion:
        self._session.add(version)
        await self._session.flush()
        return version

    async def get_version(
        self, project_id: int, pipeline_id: int, version_no: int
    ) -> PipelineVersion | None:
        return await self._session.scalar(
            select(PipelineVersion).where(
                PipelineVersion.project_id == project_id,
                PipelineVersion.pipeline_id == pipeline_id,
                PipelineVersion.version_no == version_no,
            )
        )

    async def get_version_by_id(
        self, project_id: int, version_id: int
    ) -> PipelineVersion | None:
        return await self._session.scalar(
            select(PipelineVersion).where(
                PipelineVersion.project_id == project_id,
                PipelineVersion.id == version_id,
            )
        )

    async def list_versions(
        self, project_id: int, pipeline_id: int
    ) -> list[PipelineVersion]:
        res = await self._session.scalars(
            select(PipelineVersion)
            .where(
                PipelineVersion.project_id == project_id,
                PipelineVersion.pipeline_id == pipeline_id,
            )
            .order_by(PipelineVersion.version_no.desc())
        )
        return list(res.all())
