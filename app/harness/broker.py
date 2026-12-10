"""Tool Broker 与 Replay Guard：副作用执行的唯一验签与一次性消费出口。"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.harness.capability import CapabilityClaims, CapabilityIssuerVerifier
from app.harness.errors import ReplayDetectedError
from app.harness.models import ConsumedCapability


class ToolBroker:
    """校验 Capability 令牌签名并由 Replay Guard 保证仅消费一次。"""

    def __init__(
        self,
        session: AsyncSession,
        capability_mgr: CapabilityIssuerVerifier,
    ) -> None:
        self._session = session
        self._capability = capability_mgr

    async def verify_and_consume(
        self,
        token: str,
        *,
        expected_project_id: int | None = None,
        expected_tool_intent: str | None = None,
        expected_artifact_sha256: str | None = None,
        expected_environment: str | None = None,
        expected_subject_user_id: int | None = None,
    ) -> CapabilityClaims:
        claims = self._capability.verify(
            token,
            expected_project_id=expected_project_id,
            expected_tool_intent=expected_tool_intent,
            expected_artifact_sha256=expected_artifact_sha256,
            expected_environment=expected_environment,
            expected_subject_user_id=expected_subject_user_id,
        )

        existing = await self._session.scalar(
            select(ConsumedCapability).where(ConsumedCapability.jti == claims.jti)
        )
        if existing is not None:
            raise ReplayDetectedError(
                detail=f"Replay Guard 拦截：Capability 令牌 {claims.jti} 已被消费"
            )

        record = ConsumedCapability(
            jti=claims.jti,
            project_id=claims.project_id,
            preparation_id=claims.preparation_id,
            subject_user_id=claims.subject_user_id,
            tool_intent=claims.tool_intent,
            artifact_sha256=claims.artifact_sha256,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(record)
                await self._session.flush()
        except IntegrityError as exc:
            raise ReplayDetectedError(
                detail=f"Replay Guard 拦截并发重放：Capability {claims.jti} 已消费"
            ) from exc

        return claims
