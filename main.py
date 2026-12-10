"""ETL-Agent FastAPI 控制面应用入口。"""

import sys
from typing import Any

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.assets.router import assets_router
from app.execution.router import execution_router
from app.governance.router import governance_router
from app.harness.router import harness_router
from app.iam.router import auth_router, projects_router
from app.runtime import build_lifespan
from app.shared.config.app_config import get_cfg
from app.shared.errors.exc_handlers import register_exception_handlers
from app.shared.observability.log import setup_logger
from app.shared.observability.trace import trace_middleware
from app.studio.router import studio_router


def _register_routes(app: FastAPI) -> None:
    @app.get("/health", tags=["系统状态"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "etl-agent"}

    app.include_router(auth_router)
    app.include_router(projects_router)
    app.include_router(assets_router)
    app.include_router(studio_router)
    app.include_router(harness_router)
    app.include_router(execution_router)
    app.include_router(governance_router)


def create_app(*, database_url: str | None = None, llm: Any = None) -> FastAPI:
    """创建并装配 FastAPI 应用实例。"""
    setup_logger()
    cfg = get_cfg()
    app = FastAPI(
        title="ETL-Agent 数据集成控制面",
        version="0.1.0",
        lifespan=build_lifespan(database_url=database_url, llm=llm),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.middleware("http")(trace_middleware)
    register_exception_handlers(app)
    _register_routes(app)
    return app


app = create_app()


if __name__ == "__main__":
    cfg = get_cfg()
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=cfg.port,
        loop=(
            "app.shared.async_runtime:create_event_loop"
            if sys.platform == "win32"
            else "auto"
        ),
    )
