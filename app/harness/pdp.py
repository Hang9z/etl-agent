"""策略决策点（Policy Decision Point）：输出 P0-P3 风险评级、审批要求与合规拦截结论。"""

from typing import Literal

from pydantic import BaseModel

from app.assets.models import SensitivityLevel
from app.harness.models import RiskLevel, ToolIntent
from app.iam.models import EnvironmentType


class PolicyDecision(BaseModel):
    """PDP 策略裁决结果。"""

    risk_level: RiskLevel
    decision: Literal[
        "deny",
        "require_dual_approval",
        "require_single_approval",
        "allow",
    ]
    required_slots: list[str]
    reason: str
    rules_hit: list[str]


class PolicyDecisionPoint:
    """确定性策略决策点（P0 阻断、P1 四眼双审、P2 单审、P3 自动放行）。"""

    @classmethod
    def evaluate(
        cls,
        *,
        tool_intent: str,
        environment: str,
        max_sensitivity_level: str,
        artifact_integrity_ok: bool,
        gate_passed: bool,
        has_rollback_plan: bool,
    ) -> PolicyDecision:
        rules_hit: list[str] = []

        if not artifact_integrity_ok or not gate_passed:
            rules_hit.append("PDP_INTEGRITY_OR_GATE_FAILED")
            return PolicyDecision(
                risk_level=RiskLevel.P0_CRITICAL,
                decision="deny",
                required_slots=[],
                reason="制品 SHA256 完整性校验失败或静态门禁未通过，PDP P0 级阻断",
                rules_hit=rules_hit,
            )

        if environment == EnvironmentType.PROD.value and not has_rollback_plan:
            rules_hit.append("PDP_MISSING_ROLLBACK_PLAN")
            return PolicyDecision(
                risk_level=RiskLevel.P0_CRITICAL,
                decision="deny",
                required_slots=[],
                reason="生产环境变更缺少可执行回滚方案，PDP P0 级阻断",
                rules_hit=rules_hit,
            )

        is_high_sensitivity = max_sensitivity_level in (
            SensitivityLevel.L3_CONFIDENTIAL.value,
            SensitivityLevel.L4_RESTRICTED.value,
        )
        is_high_risk_intent = tool_intent in (
            ToolIntent.PIPELINE_ROLLBACK.value,
            ToolIntent.SECRET_ROTATE.value,
        )

        if environment == EnvironmentType.PROD.value:
            rules_hit.append("PDP_PROD_DUAL_CONTROL")
        if is_high_sensitivity:
            rules_hit.append("PDP_HIGH_SENSITIVITY_PII")
        if is_high_risk_intent:
            rules_hit.append("PDP_PRIVILEGED_INTENT")

        if rules_hit:
            return PolicyDecision(
                risk_level=RiskLevel.P1_HIGH,
                decision="require_dual_approval",
                required_slots=["data_checker", "security_checker"],
                reason="命中生产发布 / L3-L4 高敏数据 / 高危操作策略，强制要求数据与安全四眼双审",
                rules_hit=rules_hit,
            )

        if environment == EnvironmentType.STAGING.value:
            rules_hit.append("PDP_STAGING_DATA_CHECK")
            return PolicyDecision(
                risk_level=RiskLevel.P2_MEDIUM,
                decision="require_single_approval",
                required_slots=["data_checker"],
                reason="预发环境执行需要数据审批人复核 Schema 与质量规则",
                rules_hit=rules_hit,
            )

        rules_hit.append("PDP_DEV_LOW_RISK_ALLOW")
        return PolicyDecision(
            risk_level=RiskLevel.P3_LOW,
            decision="allow",
            required_slots=[],
            reason="开发环境且仅含 L1/L2 非敏感字段，允许直接提交执行",
            rules_hit=rules_hit,
        )
