"""Agent Harness 控制面仓储层（严格按 project_id 多租户隔离）。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.harness.models import (
    ApprovalSlot,
    EvidenceLedgerEntry,
    ExecutionRun,
    OutboxEvent,
    Preparation,
)


class HarnessRepository:
    """封装 Preparation、ApprovalSlot、ExecutionRun、Outbox 与 EvidenceLedger 查询写入。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create_preparation(self, prep: Preparation) -> Preparation:
        self._session.add(prep)
        await self._session.flush()
        return prep

    async def get_preparation(
        self, project_id: int, prep_id: int
    ) -> Preparation | None:
        return await self._session.scalar(
            select(Preparation).where(
                Preparation.project_id == project_id,
                Preparation.id == prep_id,
            )
        )

    async def list_preparations(self, project_id: int) -> list[Preparation]:
        res = await self._session.scalars(
            select(Preparation)
            .where(Preparation.project_id == project_id)
            .order_by(Preparation.id.desc())
        )
        return list(res.all())

    async def create_approval_slot(self, slot: ApprovalSlot) -> ApprovalSlot:
        self._session.add(slot)
        await self._session.flush()
        return slot

    async def list_approval_slots(self, preparation_id: int) -> list[ApprovalSlot]:
        res = await self._session.scalars(
            select(ApprovalSlot)
            .where(ApprovalSlot.preparation_id == preparation_id)
            .order_by(ApprovalSlot.id.asc())
        )
        return list(res.all())

    async def create_execution_run(self, run: ExecutionRun) -> ExecutionRun:
        self._session.add(run)
        await self._session.flush()
        return run

    async def get_execution_run(
        self, project_id: int, run_id: int
    ) -> ExecutionRun | None:
        return await self._session.scalar(
            select(ExecutionRun).where(
                ExecutionRun.project_id == project_id,
                ExecutionRun.id == run_id,
            )
        )

    async def list_execution_runs(self, project_id: int) -> list[ExecutionRun]:
        res = await self._session.scalars(
            select(ExecutionRun)
            .where(ExecutionRun.project_id == project_id)
            .order_by(ExecutionRun.id.desc())
        )
        return list(res.all())

    async def create_outbox_event(self, event: OutboxEvent) -> OutboxEvent:
        self._session.add(event)
        await self._session.flush()
        return event

    async def list_outbox_events(self, project_id: int) -> list[OutboxEvent]:
        res = await self._session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.project_id == project_id)
            .order_by(OutboxEvent.id.desc())
        )
        return list(res.all())

    async def list_ledger_entries(
        self, project_id: int
    ) -> list[EvidenceLedgerEntry]:
        res = await self._session.scalars(
            select(EvidenceLedgerEntry)
            .where(EvidenceLedgerEntry.project_id == project_id)
            .order_by(EvidenceLedgerEntry.seq_no.asc())
        )
        return list(res.all())
