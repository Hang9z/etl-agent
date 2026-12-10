"""数据面执行与治理领域异常（RFC 9457 Problem Details）。"""

from http import HTTPStatus

from app.shared.errors.base import ProblemError


class ExecutionEngineError(ProblemError):
    """SeaTunnel 或目标/源库数据面执行异常。"""

    type = "execution-engine-error"
    title = "数据面执行引擎异常"
    status = HTTPStatus.BAD_GATEWAY


class ExecutionStateError(ProblemError):
    """ExecutionRun 或 Outbox 状态不允许执行当前操作。"""

    type = "execution-state-conflict"
    title = "执行状态冲突"
    status = HTTPStatus.CONFLICT


class RollbackError(ProblemError):
    """受管回滚执行失败或当前状态不支持回滚。"""

    type = "rollback-failed"
    title = "受管回滚失败"
    status = HTTPStatus.CONFLICT
