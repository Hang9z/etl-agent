"""数据源与元数据探查异常定义。"""

from http import HTTPStatus

from app.shared.errors.base import ProblemError


class AssetIntrospectionError(ProblemError):
    """数据源连接或只读探查失败。"""

    type = "asset-introspection-error"
    title = "数据源探查失败"
    status = HTTPStatus.BAD_REQUEST
