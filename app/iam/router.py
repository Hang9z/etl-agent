"""IAM 认证与多租户项目路由。"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.iam.dependencies import CurrentUserDep, get_iam_service, require_project_roles
from app.iam.models import RoleType, User
from app.iam.schemas import (
    DemoUserOut,
    LoginRequest,
    LoginResponse,
    MemberAssignRequest,
    MemberOut,
    ProjectCreate,
    ProjectOut,
    UserBriefOut,
    UserOut,
)
from app.iam.services import IAMService

auth_router = APIRouter(prefix="/api/v1/auth", tags=["认证与角色"])
projects_router = APIRouter(prefix="/api/v1/projects", tags=["多租户项目管理"])


@auth_router.post("/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> LoginResponse:
    """用户名密码登录并换取 JWT。"""
    return await service.login(payload.username, payload.password)


@auth_router.get("/me", response_model=UserOut)
async def get_me(
    user: CurrentUserDep,
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> UserOut:
    """获取当前登录用户信息及各项目角色。"""
    return await service.get_user_profile(user)


@auth_router.get("/demo-users", response_model=list[DemoUserOut])
async def list_demo_users(
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> list[DemoUserOut]:
    """列出系统预置演示账号，便于前端控制台切换角色体验。"""
    return await service.list_demo_users()


@auth_router.get("/users", response_model=list[UserBriefOut])
async def list_users(
    _user: CurrentUserDep,
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> list[UserBriefOut]:
    """列出可分配至项目的活跃用户列表（不含凭据哈希）。"""
    return await service.list_assignable_users()


@projects_router.get("", response_model=list[ProjectOut])
async def list_projects(
    user: CurrentUserDep,
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> list[ProjectOut]:
    """查询当前用户所属的项目列表（多租户隔离）。"""
    return await service.list_projects(user.id)


@projects_router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    user: CurrentUserDep,
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> ProjectOut:
    """创建新项目并默认将创建者登记为 Maker。"""
    return await service.create_project(payload, creator=user)


@projects_router.get("/{project_id}/members", response_model=list[MemberOut])
async def list_members(
    project_id: int,
    _user: Annotated[
        User,
        Depends(
            require_project_roles(
                RoleType.MAKER,
                RoleType.DATA_CHECKER,
                RoleType.SECURITY_CHECKER,
                RoleType.OPERATOR,
                RoleType.AUDITOR,
            )
        ),
    ],
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> list[MemberOut]:
    """查看项目成员与角色分工。"""
    return await service.list_members(project_id)


@projects_router.post(
    "/{project_id}/members",
    response_model=MemberOut,
    status_code=status.HTTP_201_CREATED,
)
async def assign_member(
    project_id: int,
    payload: MemberAssignRequest,
    _user: Annotated[
        User,
        Depends(require_project_roles(RoleType.MAKER, RoleType.OPERATOR)),
    ],
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> MemberOut:
    """为项目成员分配职责角色。"""
    return await service.assign_member(project_id, payload)


@projects_router.delete(
    "/{project_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_member(
    project_id: int,
    member_id: int,
    _user: Annotated[
        User,
        Depends(require_project_roles(RoleType.MAKER, RoleType.OPERATOR)),
    ],
    service: Annotated[IAMService, Depends(get_iam_service)],
) -> None:
    """移除项目成员职责角色绑定。"""
    await service.remove_member(project_id, member_id)
