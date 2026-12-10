"""Apache SeaTunnel Zeta 2.3.8 REST 客户端与内存态 HOCON Secret 物化工具。"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from pyhocon import ConfigFactory

_SECRET_PLACEHOLDER_PATTERN = re.compile(r"\$\{SECRET_REF:(conn_\d+)\}")
_TERMINAL_STATUSES = {"FINISHED", "FAILED", "CANCELED", "CANCELLED"}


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

    def __init__(
        self,
        rest_url: str,
        *,
        timeout: float = 20.0,
        probe_timeout: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = rest_url.rstrip("/")
        self._timeout = timeout
        self._probe_timeout = probe_timeout
        self._transport = transport

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "trust_env": False,
            "timeout": timeout if timeout is not None else self._timeout,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    @staticmethod
    def hocon_to_seatunnel_json(
        hocon_text: str, secret_map: dict[str, str]
    ) -> dict[str, Any]:
        """解析受控 HOCON 配置，并仅在内存中将 ${SECRET_REF:...} 物化为真实凭据。"""
        parsed = ConfigFactory.parse_string(hocon_text, resolve=False)
        plain = _to_plain(parsed)
        return _materialize_secrets(plain, secret_map)

    async def overview(self) -> dict[str, Any]:
        async with self._client(timeout=self._probe_timeout) as client:
            resp = await client.get(f"{self._base_url}/hazelcast/rest/maps/overview")
            resp.raise_for_status()
            return dict(resp.json())

    async def running_jobs(self) -> list[dict[str, Any]]:
        async with self._client(timeout=self._probe_timeout) as client:
            resp = await client.get(
                f"{self._base_url}/hazelcast/rest/maps/running-jobs"
            )
            resp.raise_for_status()
            data = resp.json()
            return list(data) if isinstance(data, list) else []

    async def submit_job(self, job_config: dict[str, Any]) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post(
                f"{self._base_url}/hazelcast/rest/maps/submit-job",
                json=job_config,
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def job_info(self, job_id: str) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.get(
                f"{self._base_url}/hazelcast/rest/maps/job-info/{job_id}"
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def stop_job(
        self, job_id: str, *, with_savepoint: bool = False
    ) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.post(
                f"{self._base_url}/hazelcast/rest/maps/stop-job",
                json={"jobId": job_id, "isStopWithSavePoint": with_savepoint},
            )
            resp.raise_for_status()
            return dict(resp.json())

    async def wait_for_job(
        self,
        job_id: str,
        *,
        poll_interval: float = 1.0,
        max_wait_seconds: float = 60.0,
        on_poll: Callable[[dict[str, Any]], Awaitable[bool]] | None = None,
    ) -> dict[str, Any]:
        """轮询 SeaTunnel 作业状态直到终态；支持运行时监督回调触发 stop_job 中断或超时中止。"""
        deadline = time.monotonic() + max_wait_seconds
        last_info: dict[str, Any] = {}
        while True:
            info = await self.job_info(job_id)
            last_info = dict(info)
            status_val = str(info.get("jobStatus") or "").upper()

            if on_poll is not None:
                should_continue = await on_poll(last_info)
                if not should_continue:
                    try:
                        await self.stop_job(job_id)
                    except Exception:
                        pass
                    last_info["jobStatus"] = "CANCELED"
                    last_info["aborted_by_supervisor"] = True
                    return last_info

            if status_val in _TERMINAL_STATUSES:
                return last_info

            if time.monotonic() >= deadline:
                try:
                    await self.stop_job(job_id)
                except Exception:
                    pass
                last_info["jobStatus"] = "CANCELED"
                last_info["timed_out"] = True
                return last_info

            await asyncio.sleep(poll_interval)
