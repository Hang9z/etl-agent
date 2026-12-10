"""应用运行时资源容器与 FastAPI lifespan 管理。"""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse, urlunparse

from fastapi import FastAPI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from app.assets import models as _assets_models  # noqa: F401
from app.governance import models as _governance_models  # noqa: F401
from app.harness import models as _harness_models  # noqa: F401
from app.iam import models as _iam_models  # noqa: F401
from app.shared.clients.db_manager import DatabaseManager
from app.shared.clients.lm_provider import LMProviderManager
from app.shared.config.app_config import Cfg, get_cfg
from app.shared.database.base import ControlPlaneBase
from app.shared.security.auth import Ed25519KeyPair
from app.shared.security.secrets import (
    FernetDBSecretProvider,
    SecretProvider,
    VaultKV2SecretProvider,
)
from app.studio import models as _studio_models  # noqa: F401


@dataclass(slots=True)
class AppResources:
    """进程级共享运行时资源。"""

    cfg: Cfg
    db: DatabaseManager
    secret_provider: SecretProvider
    ed25519: Ed25519KeyPair
    lm_provider: LMProviderManager
    checkpointer: Any


def _build_secret_provider(cfg: Cfg) -> SecretProvider:
    if cfg.security.secret_provider == "vault":
        return VaultKV2SecretProvider(
            vault_addr=cfg.security.vault_addr,
            vault_token=cfg.security.vault_token.get_secret_value(),
        )
    return FernetDBSecretProvider(cfg.security.fernet_key.get_secret_value())


def _resolve_langgraph_conn_string(cfg: Cfg, db_url: str) -> str | None:
    explicit = cfg.langgraph_database_url.get_secret_value().strip()
    candidate = explicit or db_url
    if not candidate.startswith("postgresql"):
        return None
    parsed = urlparse(candidate)
    clean_scheme = parsed.scheme.split("+", 1)[0]
    target_path = parsed.path if explicit else "/langgraph"
    return urlunparse(parsed._replace(scheme=clean_scheme, path=target_path))


async def create_resources(
    stack: AsyncExitStack,
    *,
    database_url: str | None = None,
    llm: Any = None,
) -> AppResources:
    """初始化运行时资源并登记逆序关闭回调。"""
    cfg = get_cfg()
    db_url = database_url or cfg.database_url.get_secret_value()
    db = DatabaseManager(db_url, ControlPlaneBase)
    stack.push_async_callback(db.close)

    secret_provider = _build_secret_provider(cfg)
    ed25519 = Ed25519KeyPair.from_pem_or_generate(cfg.security.ed25519_private_key_pem)
    lm_provider = LMProviderManager(cfg.lm_config, override_llm=llm)

    lg_conn_str = _resolve_langgraph_conn_string(cfg, db_url)
    if lg_conn_str:
        checkpointer = await stack.enter_async_context(
            AsyncPostgresSaver.from_conn_string(lg_conn_str)
        )
        await checkpointer.setup()
    else:
        checkpointer = MemorySaver()

    return AppResources(
        cfg=cfg,
        db=db,
        secret_provider=secret_provider,
        ed25519=ed25519,
        lm_provider=lm_provider,
        checkpointer=checkpointer,
    )


def build_lifespan(database_url: str | None = None, *, llm: Any = None):
    """构建 FastAPI lifespan 上下文管理器（支持测试注入内存数据库与 Mock LLM）。"""

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            resources = await create_resources(
                stack, database_url=database_url, llm=llm
            )
            await resources.db.init_tables()
            app.state.resources = resources
            yield

    return _lifespan
