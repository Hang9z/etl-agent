"""不可篡改哈希链 + Ed25519 签名证据账本（Evidence Ledger）。"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.harness.models import EvidenceLedgerEntry
from app.shared.security.auth import Ed25519KeyPair

GENESIS_HASH = "0" * 64


@dataclass(slots=True)
class LedgerVerifyResult:
    """证据链完整性与签名校验结果。"""

    valid: bool
    total_entries: int
    head_hash: str
    broken_at_seq: int | None
    detail: str


class EvidenceLedgerService:
    """维护并验证项目级关键治理事件的哈希链与 Ed25519 签名检查点。"""

    def __init__(self, session: AsyncSession, ed25519: Ed25519KeyPair) -> None:
        self._session = session
        self._ed25519 = ed25519

    @staticmethod
    def compute_block_hash(
        *,
        project_id: int,
        seq_no: int,
        event_type: str,
        actor_id: int | None,
        actor_username: str,
        resource_type: str,
        resource_id: str,
        artifact_sha256: str,
        payload_json: dict[str, Any],
        timestamp_iso: str,
        prev_hash: str,
    ) -> str:
        body = {
            "project_id": project_id,
            "seq_no": seq_no,
            "event_type": event_type,
            "actor_id": actor_id,
            "actor_username": actor_username,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "artifact_sha256": artifact_sha256,
            "payload_json": payload_json,
            "timestamp_iso": timestamp_iso,
            "prev_hash": prev_hash,
        }
        encoded = json.dumps(
            body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    async def append(
        self,
        *,
        project_id: int,
        event_type: str,
        actor_id: int | None,
        actor_username: str,
        resource_type: str,
        resource_id: str,
        artifact_sha256: str = "",
        payload_json: dict[str, Any] | None = None,
    ) -> EvidenceLedgerEntry:
        last_entry = await self._session.scalar(
            select(EvidenceLedgerEntry)
            .where(EvidenceLedgerEntry.project_id == project_id)
            .order_by(EvidenceLedgerEntry.seq_no.desc())
            .limit(1)
        )
        seq_no = (last_entry.seq_no + 1) if last_entry is not None else 1
        prev_hash = last_entry.block_hash if last_entry is not None else GENESIS_HASH
        ts_iso = datetime.now(UTC).isoformat(timespec="microseconds")
        payload = dict(payload_json or {})

        block_hash = self.compute_block_hash(
            project_id=project_id,
            seq_no=seq_no,
            event_type=event_type,
            actor_id=actor_id,
            actor_username=actor_username,
            resource_type=resource_type,
            resource_id=resource_id,
            artifact_sha256=artifact_sha256,
            payload_json=payload,
            timestamp_iso=ts_iso,
            prev_hash=prev_hash,
        )
        signature = self._ed25519.sign(block_hash.encode("ascii"))

        entry = EvidenceLedgerEntry(
            project_id=project_id,
            seq_no=seq_no,
            event_type=event_type,
            actor_id=actor_id,
            actor_username=actor_username,
            resource_type=resource_type,
            resource_id=resource_id,
            artifact_sha256=artifact_sha256,
            payload_json=payload,
            timestamp_iso=ts_iso,
            prev_hash=prev_hash,
            block_hash=block_hash,
            signature=signature,
        )
        self._session.add(entry)
        await self._session.flush()
        return entry

    async def verify_chain(self, project_id: int) -> LedgerVerifyResult:
        res = await self._session.scalars(
            select(EvidenceLedgerEntry)
            .where(EvidenceLedgerEntry.project_id == project_id)
            .order_by(EvidenceLedgerEntry.seq_no.asc())
        )
        entries = list(res.all())
        if not entries:
            return LedgerVerifyResult(
                valid=True,
                total_entries=0,
                head_hash=GENESIS_HASH,
                broken_at_seq=None,
                detail="账本为空，无区块",
            )

        expected_prev = GENESIS_HASH
        for idx, entry in enumerate(entries, start=1):
            if entry.seq_no != idx:
                return LedgerVerifyResult(
                    valid=False,
                    total_entries=len(entries),
                    head_hash=entries[-1].block_hash,
                    broken_at_seq=entry.seq_no,
                    detail=f"区块序号不连续：期望 seq_no={idx}，实际 {entry.seq_no}",
                )
            if entry.prev_hash != expected_prev:
                return LedgerVerifyResult(
                    valid=False,
                    total_entries=len(entries),
                    head_hash=entries[-1].block_hash,
                    broken_at_seq=entry.seq_no,
                    detail=f"区块 {entry.seq_no} prev_hash 断链",
                )
            recomputed = self.compute_block_hash(
                project_id=entry.project_id,
                seq_no=entry.seq_no,
                event_type=entry.event_type,
                actor_id=entry.actor_id,
                actor_username=entry.actor_username,
                resource_type=entry.resource_type,
                resource_id=entry.resource_id,
                artifact_sha256=entry.artifact_sha256,
                payload_json=entry.payload_json,
                timestamp_iso=entry.timestamp_iso,
                prev_hash=entry.prev_hash,
            )
            if recomputed != entry.block_hash:
                return LedgerVerifyResult(
                    valid=False,
                    total_entries=len(entries),
                    head_hash=entries[-1].block_hash,
                    broken_at_seq=entry.seq_no,
                    detail=f"区块 {entry.seq_no} 哈希校验不匹配（内容疑遭篡改）",
                )
            if not self._ed25519.verify(
                entry.block_hash.encode("ascii"), entry.signature
            ):
                return LedgerVerifyResult(
                    valid=False,
                    total_entries=len(entries),
                    head_hash=entries[-1].block_hash,
                    broken_at_seq=entry.seq_no,
                    detail=f"区块 {entry.seq_no} Ed25519 签名验证失败",
                )
            expected_prev = entry.block_hash

        return LedgerVerifyResult(
            valid=True,
            total_entries=len(entries),
            head_hash=entries[-1].block_hash,
            broken_at_seq=None,
            detail=f"全部 {len(entries)} 条证据区块哈希链与 Ed25519 签名验证通过",
        )
