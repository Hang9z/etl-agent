"""数据源连接与只读脱敏元数据探查路由。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.assets.schemas import (
    ConnectionCreate,
    ConnectionOut,
    ConnectionTestOut,
    ProfileOut,
    ProfileRequest,
    SecretRotateOut,
    SecretRotateRequest,
)
from app.assets.services import AssetsService
from app.iam.dependencies import DBSessionDep, require_project_roles
from app.iam.models import RoleType, User

assets_router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    tags=["数据源与元数据探查"],
)

_ALL_PROJECT_ROLES = (
    RoleType.MAKER,
    RoleType.DATA_CHECKER,
    RoleType.SECURITY_CHECKER,
    RoleType.OPERATOR,
    RoleType.AUDITOR,
)


async def get_assets_service(
    request: Request,
    session: DBSessionDep,
) -> AssetsService:
    resources = request.app.state.resources
    return AssetsService(session, resources.secret_provider)


@assets_router.get("/connections", response_model=list[ConnectionOut])
async def list_connections(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> list[ConnectionOut]:
    return await service.list_connections(project_id)


@assets_router.post(
    "/connections",
    response_model=ConnectionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_connection(
    project_id: int,
    payload: ConnectionCreate,
    user: Annotated[
        User, Depends(require_project_roles(RoleType.MAKER, RoleType.OPERATOR))
    ],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> ConnectionOut:
    return await service.create_connection(project_id, payload, user_id=user.id)


@assets_router.delete(
    "/connections/{connection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_connection(
    project_id: int,
    connection_id: int,
    _user: Annotated[
        User, Depends(require_project_roles(RoleType.MAKER, RoleType.OPERATOR))
    ],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> None:
    await service.delete_connection(project_id, connection_id)


@assets_router.post(
    "/connections/{connection_id}/test",
    response_model=ConnectionTestOut,
)
async def test_connection(
    project_id: int,
    connection_id: int,
    _user: Annotated[
        User, Depends(require_project_roles(RoleType.MAKER, RoleType.OPERATOR))
    ],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> ConnectionTestOut:
    return await service.test_connection(project_id, connection_id)


@assets_router.get(
    "/connections/{connection_id}/assets",
    response_model=list[str],
)
async def list_assets(
    project_id: int,
    connection_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> list[str]:
    return await service.list_assets(project_id, connection_id)


@assets_router.post(
    "/connections/{connection_id}/profile",
    response_model=ProfileOut,
    status_code=status.HTTP_201_CREATED,
)
async def profile_asset(
    project_id: int,
    connection_id: int,
    payload: ProfileRequest,
    _user: Annotated[
        User, Depends(require_project_roles(RoleType.MAKER, RoleType.OPERATOR))
    ],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> ProfileOut:
    return await service.profile_asset(project_id, connection_id, payload)


@assets_router.get("/profiles", response_model=list[ProfileOut])
async def list_profiles(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> list[ProfileOut]:
    return await service.list_profiles(project_id)


@assets_router.get("/profiles/{profile_id}", response_model=ProfileOut)
async def get_profile(
    project_id: int,
    profile_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> ProfileOut:
    return await service.get_profile(project_id, profile_id)


@assets_router.post(
    "/connections/{connection_id}/rotate-secret",
    response_model=SecretRotateOut,
)
async def rotate_connection_secret(
    project_id: int,
    connection_id: int,
    payload: SecretRotateRequest,
    request: Request,
    user: Annotated[User, Depends(require_project_roles(RoleType.OPERATOR))],
    service: Annotated[AssetsService, Depends(get_assets_service)],
) -> SecretRotateOut:
    resources = request.app.state.resources
    return await service.rotate_secret(
        project_id,
        connection_id,
        payload,
        actor=user,
        ed25519=resources.ed25519,
    )
