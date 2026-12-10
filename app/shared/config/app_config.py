"""应用配置加载与强类型模型。"""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

import dotenv
from omegaconf import OmegaConf
from pydantic import BaseModel, ConfigDict, Field, SecretStr

ROOT_DIR = Path(__file__).parents[3]
CONFIG_DIR = ROOT_DIR / "conf"
CONFIG_FILE = CONFIG_DIR / "app_config.yaml"


class AppConfigModel(BaseModel):
    """拒绝未知字段的应用配置基类。"""

    model_config = ConfigDict(extra="forbid")


class LogCfg(AppConfigModel):
    """日志配置。"""

    level: str = Field(min_length=1)
    rotation: str = Field(min_length=1)


class SecurityCfg(AppConfigModel):
    """认证、凭据加密与 Ed25519 签名配置。"""

    jwt_secret: SecretStr = Field(min_length=16)
    jwt_expire_minutes: int = Field(gt=0)
    fernet_key: SecretStr = Field(min_length=44, max_length=44)
    ed25519_private_key_pem: str = ""
    secret_provider: Literal["fernet_db", "vault"] = "fernet_db"
    vault_addr: str = "http://127.0.0.1:8200"
    vault_token: SecretStr = SecretStr("")


class SeaTunnelCfg(AppConfigModel):
    """SeaTunnel Zeta 数据面配置。"""

    rest_url: str = Field(min_length=1)
    mode: Literal["rest", "cli"] = "rest"


class ModelCfg(AppConfigModel):
    """语言模型配置。"""

    model_provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    base_url: str = Field(min_length=1)
    api_key: SecretStr = SecretStr("")
    params: dict[str, Any] = Field(default_factory=dict)


class LMConfigCfg(AppConfigModel):
    """语言模型集合与默认模型配置。"""

    use: str = Field(min_length=1)
    models: dict[str, ModelCfg]


class Cfg(AppConfigModel):
    """ETL-Agent 全局配置。"""

    port: int = Field(ge=1, le=65535)
    cors_origins: list[str]
    log: LogCfg
    database_url: SecretStr = Field(min_length=1)
    langgraph_database_url: SecretStr = SecretStr("")
    redis_url: SecretStr = Field(min_length=1)
    security: SecurityCfg
    seatunnel: SeaTunnelCfg
    lm_config: LMConfigCfg


def load_config(config_file: Path | None = None) -> Cfg:
    """从 .env 与 app_config.yaml 加载配置。"""
    dotenv.load_dotenv(CONFIG_DIR / ".env", override=False)
    target = config_file or CONFIG_FILE
    loaded = OmegaConf.load(target)
    primitive = OmegaConf.to_container(loaded, resolve=True)
    return Cfg.model_validate(cast(dict[str, Any], primitive))


@lru_cache(maxsize=1)
def get_cfg() -> Cfg:
    """返回缓存的全局配置单例。"""
    return load_config()
