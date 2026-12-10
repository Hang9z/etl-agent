"""受管敏感凭据存储提供者（SecretProvider：Fernet 加密库存储 + Vault KV v2 适配器）。"""

from typing import Protocol

import httpx
from cryptography.fernet import Fernet, InvalidToken


class SecretProviderError(RuntimeError):
    """敏感凭据存取或解密失败异常。"""


class SecretProvider(Protocol):
    """敏感凭据抽象接口：业务表只保存 secret_ref，绝不存明文。"""

    async def encrypt_or_store(self, ref_hint: str, plaintext: str) -> str:
        """加密或托管明文凭据，返回可持久化存储的 secret_ref。"""
        ...

    async def decrypt_or_fetch(self, secret_ref: str) -> str:
        """根据 secret_ref 在内存临时解出明文凭据。"""
        ...


class FernetDBSecretProvider:
    """基于 Fernet 对称加密的数据库凭据托管实现（零外部依赖默认实现）。"""

    _PREFIX = "fernet:"

    def __init__(self, fernet_key: str) -> None:
        try:
            self._fernet = Fernet(fernet_key.encode("ascii"))
        except Exception as exc:
            raise SecretProviderError("Fernet 密钥格式无效") from exc

    async def encrypt_or_store(self, ref_hint: str, plaintext: str) -> str:
        token = self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return f"{self._PREFIX}{token}"

    async def decrypt_or_fetch(self, secret_ref: str) -> str:
        if not secret_ref.startswith(self._PREFIX):
            raise SecretProviderError("不支持的 secret_ref 前缀")
        token = secret_ref.removeprefix(self._PREFIX)
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise SecretProviderError("凭据密文解密失败") from exc


class VaultKV2SecretProvider:
    """基于 HashiCorp Vault KV v2 的生产凭据托管适配器。"""

    _PREFIX = "vault://kv/"

    def __init__(self, vault_addr: str, vault_token: str) -> None:
        self._base_url = vault_addr.rstrip("/")
        self._token = vault_token

    async def encrypt_or_store(self, ref_hint: str, plaintext: str) -> str:
        clean_path = ref_hint.strip("/")
        url = f"{self._base_url}/v1/secret/data/{clean_path}"
        headers = {"X-Vault-Token": self._token}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(url, headers=headers, json={"data": {"secret": plaintext}})
            if resp.status_code >= 400:
                raise SecretProviderError(f"写入 Vault 失败: status={resp.status_code}")
        return f"{self._PREFIX}{clean_path}"

    async def decrypt_or_fetch(self, secret_ref: str) -> str:
        if not secret_ref.startswith(self._PREFIX):
            raise SecretProviderError("无效的 Vault secret_ref")
        clean_path = secret_ref.removeprefix(self._PREFIX)
        url = f"{self._base_url}/v1/secret/data/{clean_path}"
        headers = {"X-Vault-Token": self._token}
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code >= 400:
                raise SecretProviderError(f"读取 Vault 失败: status={resp.status_code}")
            payload = resp.json()
        try:
            return str(payload["data"]["data"]["secret"])
        except (KeyError, TypeError) as exc:
            raise SecretProviderError("Vault 响应结构异常") from exc
