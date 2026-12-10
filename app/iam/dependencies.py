"""IAM FastAPI 依赖注入：Bearer Token 解析与项目级角色鉴权。"""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

import jwt
from fastapi import Depends, Path, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.iam.errors import AuthenticationError, ForbiddenError
from app.iam.models import RoleType, User
from app.iam.repositories import IAMRepository
from app.iam.services import IAMService
from app.shared.observability import context

_bearer_scheme = HTTPBearer(auto_error=False)


def get_iam_resources(request: Request) -> Any:
    """从 app.state 获取运行时资源容器。"""
    return request.app.state.resources


async def get_db_session(request: Request):
    """为当前请求分配独立控制面数据库异步会话。"""
    resources = get_iam_resources(request)
    async with resources.db.session() as session:
        yield session


DBSessionDep = Annotated[AsyncSession, Depends(get_db_session)]


async def get_iam_service(
    request: Request,
    session: DBSessionDep,
) -> IAMService:
    resources = get_iam_resources(request)
    return IAMService(
        session,
        jwt_secret=resources.cfg.security.jwt_secret.get_secret_value(),
        jwt_expire_minutes=resources.cfg.security.jwt_expire_minutes,
    )


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    session: DBSessionDep,
) -> User:
    """解析 Bearer JWT 并校验用户状态。"""
    if credentials is None or not credentials.credentials:
        raise AuthenticationError(detail="缺少 Bearer 访问令牌")

    resources = get_iam_resources(request)
    secret = resources.cfg.security.jwt_secret.get_secret_value()
    try:
        payload = jwt.decode(credentials.credentials, secret, algorithms=["HS256"])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError(detail="无效或已过期的访问令牌") from exc

    repo = IAMRepository(session)
    user = await repo.get_user_by_id(user_id)
    if user is None or not user.is_active:
        raise AuthenticationError(detail="用户不存在或已停用")

    context.user_id_ctx.set(str(user.id))
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def require_project_roles(
    *allowed_roles: RoleType,
) -> Callable[..., Coroutine[Any, Any, User]]:
    """声明式项目隔离 + 角色校验依赖工厂。"""
    allowed_set = {role.value for role in allowed_roles}

    async def _checker(
        project_id: Annotated[int, Path(gt=0)],
        user: CurrentUserDep,
        session: DBSessionDep,
    ) -> User:
        repo = IAMRepository(session)
        member_roles = await repo.get_member_roles(project_id, user.id)
        if not member_roles:
            raise ForbiddenError(detail=f"您不是项目 {project_id} 的成员，禁止跨项目访问")
        if allowed_set and not (member_roles & allowed_set):
            raise ForbiddenError(
                detail=f"当前操作需要角色 {sorted(allowed_set)}，您持有 {sorted(member_roles)}"
            )
        return user

    return _checker
