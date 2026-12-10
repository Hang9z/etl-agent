"""Ed25519 短时单次 Capability 能力令牌签发与上下文绑定校验器。"""

import base64
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pydantic import BaseModel, ValidationError

from app.harness.errors import CapabilityError
from app.shared.security.auth import Ed25519KeyPair


class CapabilityClaims(BaseModel):
    """Capability 令牌内嵌不可篡改声明。"""

    jti: str
    project_id: int
    preparation_id: int
    pipeline_version_id: int
    tool_intent: str
    subject_user_id: int
    environment: str
    artifact_sha256: str
    input_fingerprint_sha256: str
    iat: int
    exp: int


class CapabilityIssuerVerifier:
    """基于 Ed25519 非对称签名的单次能力令牌签发与验证器（默认 5 分钟有效期）。"""

    DEFAULT_TTL_SECONDS = 300

    def __init__(self, ed25519: Ed25519KeyPair) -> None:
        self._ed25519 = ed25519

    def issue(
        self,
        *,
        project_id: int,
        preparation_id: int,
        pipeline_version_id: int,
        tool_intent: str,
        subject_user_id: int,
        environment: str,
        artifact_sha256: str,
        input_fingerprint_sha256: str,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> tuple[str, CapabilityClaims, datetime]:
        now = datetime.now(UTC)
        exp_dt = now + timedelta(seconds=ttl_seconds)
        claims = CapabilityClaims(
            jti=f"cap_{uuid4().hex}",
            project_id=project_id,
            preparation_id=preparation_id,
            pipeline_version_id=pipeline_version_id,
            tool_intent=tool_intent,
            subject_user_id=subject_user_id,
            environment=environment,
            artifact_sha256=artifact_sha256,
            input_fingerprint_sha256=input_fingerprint_sha256,
            iat=int(now.timestamp()),
            exp=int(exp_dt.timestamp()),
        )
        canonical_json = json.dumps(
            claims.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        payload_b64 = base64.urlsafe_b64encode(canonical_json).decode("ascii")
        sig_b64 = self._ed25519.sign(payload_b64.encode("ascii"))
        return f"{payload_b64}.{sig_b64}", claims, exp_dt

    def verify(
        self,
        token: str,
        *,
        expected_project_id: int | None = None,
        expected_tool_intent: str | None = None,
        expected_artifact_sha256: str | None = None,
        expected_environment: str | None = None,
        expected_subject_user_id: int | None = None,
        now_ts: int | None = None,
    ) -> CapabilityClaims:
        parts = token.strip().split(".")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise CapabilityError(detail="Capability 令牌格式非法")

        payload_b64, sig_b64 = parts
        if not self._ed25519.verify(payload_b64.encode("ascii"), sig_b64):
            raise CapabilityError(detail="Capability 令牌 Ed25519 签名校验失败")

        try:
            raw_bytes = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
            claims = CapabilityClaims.model_validate(json.loads(raw_bytes.decode("utf-8")))
        except (ValueError, json.JSONDecodeError, ValidationError) as exc:
            raise CapabilityError(detail=f"Capability 载荷解析失败: {exc}") from exc

        current_ts = now_ts if now_ts is not None else int(datetime.now(UTC).timestamp())
        if claims.exp <= current_ts:
            raise CapabilityError(detail="Capability 令牌已超过 5 分钟有效期")

        if expected_project_id is not None and claims.project_id != expected_project_id:
            raise CapabilityError(detail="Capability 令牌与目标 project_id 不匹配")
        if expected_tool_intent is not None and claims.tool_intent != expected_tool_intent:
            raise CapabilityError(detail="Capability 令牌与目标 tool_intent 不匹配")
        if (
            expected_artifact_sha256 is not None
            and claims.artifact_sha256 != expected_artifact_sha256
        ):
            raise CapabilityError(detail="Capability 令牌与制品 artifact_sha256 不匹配")
        if expected_environment is not None and claims.environment != expected_environment:
            raise CapabilityError(detail="Capability 令牌与运行环境不匹配")
        if (
            expected_subject_user_id is not None
            and claims.subject_user_id != expected_subject_user_id
        ):
            raise CapabilityError(detail="Capability 令牌与执行主体用户不匹配")

        return claims
