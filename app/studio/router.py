"""Pipeline Studio HTTP 路由：LangGraph 设计会话、静态门禁校验、不可变版本冻结与 Diff。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.iam.dependencies import DBSessionDep, require_project_roles
from app.iam.models import RoleType, User
from app.studio.schemas import (
    DesignSessionCreate,
    DesignSessionOut,
    DesignSessionResume,
    DesignSessionValidateRequest,
    FreezeVersionRequest,
    PipelineOut,
    PipelineVersionOut,
    VersionDiffOut,
)
from app.studio.services import StudioService

studio_router = APIRouter(
    prefix="/api/v1/projects/{project_id}",
    tags=["Pipeline Studio 与版本控制"],
)

_ALL_PROJECT_ROLES = (
    RoleType.MAKER,
    RoleType.DATA_CHECKER,
    RoleType.SECURITY_CHECKER,
    RoleType.OPERATOR,
    RoleType.AUDITOR,
)


async def get_studio_service(
    request: Request,
    session: DBSessionDep,
) -> StudioService:
    resources = request.app.state.resources
    return StudioService(
        session,
        lm_provider=resources.lm_provider,
        checkpointer=resources.checkpointer,
    )


@studio_router.post(
    "/studio/sessions",
    response_model=DesignSessionOut,
    status_code=status.HTTP_201_CREATED,
)
async def start_design_session(
    project_id: int,
    payload: DesignSessionCreate,
    user: Annotated[User, Depends(require_project_roles(RoleType.MAKER))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> DesignSessionOut:
    return await service.start_session(project_id, payload, user_id=user.id)


@studio_router.get(
    "/studio/sessions",
    response_model=list[DesignSessionOut],
)
async def list_design_sessions(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> list[DesignSessionOut]:
    return await service.list_sessions(project_id)


@studio_router.get(
    "/studio/sessions/{session_id}",
    response_model=DesignSessionOut,
)
async def get_design_session(
    project_id: int,
    session_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> DesignSessionOut:
    return await service.get_session(project_id, session_id)


@studio_router.post(
    "/studio/sessions/{session_id}/resume",
    response_model=DesignSessionOut,
)
async def resume_design_session(
    project_id: int,
    session_id: int,
    payload: DesignSessionResume,
    _user: Annotated[User, Depends(require_project_roles(RoleType.MAKER))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> DesignSessionOut:
    return await service.resume_session(project_id, session_id, payload)


@studio_router.post(
    "/studio/sessions/{session_id}/validate",
    response_model=DesignSessionOut,
)
async def validate_design_session(
    project_id: int,
    session_id: int,
    payload: DesignSessionValidateRequest,
    _user: Annotated[User, Depends(require_project_roles(RoleType.MAKER))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> DesignSessionOut:
    return await service.validate_session(project_id, session_id, payload)


@studio_router.post(
    "/studio/sessions/{session_id}/freeze",
    response_model=PipelineVersionOut,
    status_code=status.HTTP_201_CREATED,
)
async def freeze_pipeline_version(
    project_id: int,
    session_id: int,
    user: Annotated[User, Depends(require_project_roles(RoleType.MAKER))],
    service: Annotated[StudioService, Depends(get_studio_service)],
    payload: FreezeVersionRequest | None = None,
) -> PipelineVersionOut:
    return await service.freeze_version(
        project_id,
        session_id,
        payload or FreezeVersionRequest(),
        user_id=user.id,
    )


@studio_router.get(
    "/pipelines",
    response_model=list[PipelineOut],
)
async def list_pipelines(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> list[PipelineOut]:
    return await service.list_pipelines(project_id)


@studio_router.get(
    "/pipelines/{pipeline_id}",
    response_model=PipelineOut,
)
async def get_pipeline(
    project_id: int,
    pipeline_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> PipelineOut:
    return await service.get_pipeline(project_id, pipeline_id)


@studio_router.get(
    "/pipelines/{pipeline_id}/versions",
    response_model=list[PipelineVersionOut],
)
async def list_pipeline_versions(
    project_id: int,
    pipeline_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> list[PipelineVersionOut]:
    return await service.list_versions(project_id, pipeline_id)


@studio_router.get(
    "/pipelines/{pipeline_id}/versions/diff",
    response_model=VersionDiffOut,
)
async def diff_pipeline_versions(
    project_id: int,
    pipeline_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[StudioService, Depends(get_studio_service)],
    from_version: int = Query(ge=1),
    to_version: int = Query(ge=1),
) -> VersionDiffOut:
    return await service.diff_versions(
        project_id, pipeline_id, from_version, to_version
    )


@studio_router.get(
    "/pipelines/{pipeline_id}/versions/{version_no}",
    response_model=PipelineVersionOut,
)
async def get_pipeline_version(
    project_id: int,
    pipeline_id: int,
    version_no: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[StudioService, Depends(get_studio_service)],
) -> PipelineVersionOut:
    return await service.get_version(project_id, pipeline_id, version_no)
