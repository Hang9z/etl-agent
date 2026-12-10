"""Pipeline Studio 领域异常（RFC 9457 Problem Details）。"""

from http import HTTPStatus

from app.shared.errors.base import ProblemError


class StudioValidationError(ProblemError):
    """需求输入、状态转换或结构化方案校验失败。"""

    type = "studio-validation-error"
    title = "Studio 参数校验失败"
    status = HTTPStatus.UNPROCESSABLE_ENTITY


class GateValidationError(ProblemError):
    """确定性静态门禁未通过，拒绝冻结版本或发布。"""

    type = "gate-validation-failed"
    title = "确定性门禁校验未通过"
    status = HTTPStatus.UNPROCESSABLE_ENTITY


class ImmutableArtifactError(ProblemError):
    """尝试修改或覆盖已冻结的不可变版本制品。"""

    type = "immutable-artifact-conflict"
    title = "不可变版本禁止修改"
    status = HTTPStatus.CONFLICT


class SessionStateError(ProblemError):
    """设计会话当前状态不支持此操作（如未中断却调用 resume 等）。"""

    type = "session-state-conflict"
    title = "设计会话状态冲突"
    status = HTTPStatus.CONFLICT
