"""Agent Harness 领域异常（RFC 9457 Problem Details）。"""

from http import HTTPStatus

from app.shared.errors.base import ProblemError


class PolicyDeniedError(ProblemError):
    """PDP 策略决策点拒绝执行（P0 高危或合规失败）。"""

    type = "policy-denied"
    title = "策略决策拒绝 (PDP Deny)"
    status = HTTPStatus.FORBIDDEN


class SoDViolationError(ProblemError):
    """违反四眼原则与强制职责分离规则。"""

    type = "sod-violation"
    title = "职责分离约束拦截 (SoD)"
    status = HTTPStatus.FORBIDDEN


class CapabilityError(ProblemError):
    """Ed25519 Capability 令牌签名无效、已过期或绑定上下文不匹配。"""

    type = "capability-invalid"
    title = "执行能力令牌无效"
    status = HTTPStatus.FORBIDDEN


class ReplayDetectedError(ProblemError):
    """Replay Guard 检测到单次 Capability 令牌重放攻击。"""

    type = "capability-replay-detected"
    title = "检测到能力令牌重放"
    status = HTTPStatus.CONFLICT


class HarnessStateError(ProblemError):
    """Preparation / Approval 状态流转不合法或已过期。"""

    type = "harness-state-conflict"
    title = "执行协议状态冲突"
    status = HTTPStatus.CONFLICT


class IntegrityTamperError(ProblemError):
    """不可变制品摘要或准备单输入指纹校验失败（疑似篡改）。"""

    type = "artifact-integrity-error"
    title = "制品或准备单指纹校验失败"
    status = HTTPStatus.CONFLICT
