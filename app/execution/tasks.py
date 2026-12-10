"""Celery 异步执行任务与 Transactional Outbox Beat 轮询器。"""

from contextlib import AsyncExitStack
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.execution.celery_app import celery_app
from app.harness.models import OutboxEvent, OutboxStatus
from app.runtime import create_resources
from app.shared.async_runtime import run_async


async def _run_execution_async(
    project_id: int, run_id: int, capability_token: str | None
) -> dict[str, Any]:
    from app.execution.services import ExecutionService

    async with AsyncExitStack() as stack:
        resources = await create_resources(stack)
        async with resources.db.session() as session:
            service = ExecutionService(
                session,
                secret_provider=resources.secret_provider,
                ed25519=resources.ed25519,
                seatunnel_rest_url=resources.cfg.seatunnel.rest_url,
            )
            run_out = await service.execute_run(
                project_id,
                run_id,
                capability_token=capability_token,
            )
            return {
                "run_id": run_out.id,
                "status": run_out.status.value,
                "metrics": run_out.metrics_json,
            }


async def _poll_outbox_async() -> int:
    dispatched = 0
    async with AsyncExitStack() as stack:
        resources = await create_resources(stack)
        async with resources.db.session() as session:
            res = await session.scalars(
                select(OutboxEvent)
                .where(
                    OutboxEvent.status == OutboxStatus.PENDING.value,
                    OutboxEvent.event_type == "execution.dispatch",
                )
                .order_by(OutboxEvent.id.asc())
                .limit(20)
            )
            events = list(res.all())
            for ev in events:
                payload = dict(ev.payload_json or {})
                run_id = int(payload["execution_run_id"])
                token = payload.get("capability_token")
                ev.status = OutboxStatus.DISPATCHED.value
                ev.dispatched_at = datetime.now(UTC)
                execute_run_task.delay(ev.project_id, run_id, token)
                dispatched += 1
            if dispatched:
                await session.commit()
    return dispatched


@celery_app.task(name="app.execution.tasks.execute_run_task")
def execute_run_task(
    project_id: int, run_id: int, capability_token: str | None = None
) -> dict[str, Any]:
    """Celery Worker 消费受管执行命令并在验证 Ed25519 Capability 后运行数据面任务。"""
    return run_async(_run_execution_async(project_id, run_id, capability_token))


@celery_app.task(name="app.execution.tasks.poll_outbox_task")
def poll_outbox_task() -> int:
    """Celery Beat 周期扫描 Pending OutboxEvent 并投递至 Worker 队列。"""
    return run_async(_poll_outbox_async())
