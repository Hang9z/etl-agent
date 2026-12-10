"""IAM 模块业务异常。"""

from http import HTTPStatus

from app.shared.errors.base import ProblemError


class AuthenticationError(ProblemError):
    """未登录或凭证无效。"""

    type = "authentication-required"
    title = "身份认证失败"
    status = HTTPStatus.UNAUTHORIZED


class ForbiddenError(ProblemError):
    """无项目权限或角色不匹配。"""

    type = "forbidden"
    title = "权限不足"
    status = HTTPStatus.FORBIDDEN


class NotFoundError(ProblemError):
    """资源不存在。"""

    type = "resource-not-found"
    title = "资源不存在"
    status = HTTPStatus.NOT_FOUND


class ConflictError(ProblemError):
    """唯一性冲突或状态冲突。"""

    type = "resource-conflict"
    title = "资源冲突"
    status = HTTPStatus.CONFLICT
