"""控制面异步数据库客户端管理器（兼容 PostgreSQL 与测试用 SQLite）。"""

from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool


class DatabaseManager:
    """异步数据库连接池与会话工厂管理器。"""

    def __init__(self, database_url: str, base: type[DeclarativeBase]) -> None:
        self._base = base
        engine_kwargs: dict[str, Any] = {"echo": False}

        if database_url.startswith("sqlite"):
            # SQLite 内存库在测试中需共享连接
            if ":memory:" in database_url:
                engine_kwargs["poolclass"] = StaticPool
            engine_kwargs["connect_args"] = {"check_same_thread": False}
        else:
            engine_kwargs.update(
                pool_size=10,
                max_overflow=20,
                pool_pre_ping=True,
                pool_recycle=1800,
                pool_timeout=30,
            )

        self.engine: AsyncEngine = create_async_engine(database_url, **engine_kwargs)
        self.session: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def init_tables(self) -> None:
        """创建尚未存在的表结构。"""
        async with self.engine.begin() as conn:
            await conn.run_sync(self._base.metadata.create_all)

    async def close(self) -> None:
        """释放数据库连接池。"""
        await self.engine.dispose()
