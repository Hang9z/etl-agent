"""Apache SeaTunnel Zeta 2.3.8 REST 客户端与内存态 HOCON Secret 物化工具。"""

import re
from typing import Any

import httpx
from pyhocon import ConfigFactory

_SECRET_PLACEHOLDER_PATTERN = re.compile(r"\$\{SECRET_REF:(conn_\d+)\}")


def _to_plain(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _to_plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_plain(item) for item in obj]
    return obj


def _materialize_secrets(obj: Any, secret_map: dict[str, str]) -> Any:
    if isinstance(obj, str):
        return _SECRET_PLACEHOLDER_PATTERN.sub(
            lambda m: secret_map.get(m.group(1), ""), obj
        )
    if isinstance(obj, dict):
        return {k: _materialize_secrets(v, secret_map) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_materialize_secrets(item, secret_map) for item in obj]
    return obj


class SeaTunnelClient:
    """封装 SeaTunnel Zeta 引擎 REST 接口（强制禁用系统 HTTP 代理直连集群）。"""

    def __init__(self, rest_url: str, *, timeout: float = 20.0) -> None:
        self._base_url = rest_url.rstrip("/")
        self._timeout = timeout

    @staticmethod
    def hocon_to_seatunnel_json(
        hocon_text: str, secret_map: dict[str, str]
    ) -> dict[str, Any]:
        """解析受控 HOCON 配置，并仅在内存中将 ${SECRET_REF:...} 物化为真实凭据。"""
        parsed = ConfigFactory.parse_string(hocon_text, resolve=False)
        plain = _to_plain(parsed)
        return _materialize_secrets(plain, secret_map)

    async def overview(self) -> dict[str, Any]:
        async with httpx.AsyncClient(
            trust_env=False, timeout=self._timeout
        ) as client:
            resp = await client.get(f"{self._base_url}/hazelcast/rest/maps/overview")
            resp.raise_for_status()
            return dict(resp.json())

    async def running_jobs(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(
            trust_env=False, timeout=self._timeout
        ) as client:
            resp = await client.get(
                f"{self._base_url}/hazelcast/rest/maps/running-jobs"
            )
            resp.raise_for_status()
            data = resp.json()
            return list(data) if isinstance(data, list) else []

    async def submit_job(self, job_config: dict[str, Any]) -> dict[str, Any]:
        async with httpx.AsyncClient(
            trust_env=False, timeout=self._timeout
        ) as client:
            resp = await client.post(
                f"{self._base_url}/hazelcast/rest/maps/submit-job",
                json=job_config,
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def job_info(self, job_id: str) -> dict[str, Any]:
        async with httpx.AsyncClient(
            trust_env=False, timeout=self._timeout
        ) as client:
            resp = await client.get(
                f"{self._base_url}/hazelcast/rest/maps/job-info/{job_id}"
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def stop_job(
        self, job_id: str, *, with_savepoint: bool = False
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            trust_env=False, timeout=self._timeout
        ) as client:
            resp = await client.post(
                f"{self._base_url}/hazelcast/rest/maps/stop-job",
                json={"jobId": job_id, "isStopWithSavePoint": with_savepoint},
            )
            resp.raise_for_status()
            return dict(resp.json())
