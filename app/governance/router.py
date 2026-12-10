"""安全治理、分层 Benchmark 与项目总览工作台路由。"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status

from app.governance.schemas import (
    BenchmarkRunOut,
    BenchmarkRunRequest,
    ProjectOverviewOut,
    SecurityPolicyCreate,
    SecurityPolicyOut,
)
from app.governance.services import GovernanceService
from app.iam.dependencies import DBSessionDep, require_project_roles
from app.iam.models import RoleType, User

governance_router = APIRouter(
    prefix="/api/v1/projects/{project_id}/governance",
    tags=["安全治理、Benchmark 与总览"],
)

_ALL_PROJECT_ROLES = (
    RoleType.MAKER,
    RoleType.DATA_CHECKER,
    RoleType.SECURITY_CHECKER,
    RoleType.OPERATOR,
    RoleType.AUDITOR,
)


async def get_governance_service(
    request: Request,
    session: DBSessionDep,
) -> GovernanceService:
    resources = request.app.state.resources
    return GovernanceService(
        session,
        ed25519=resources.ed25519,
        seatunnel_rest_url=resources.cfg.seatunnel.rest_url,
    )


@governance_router.get(
    "/overview",
    response_model=ProjectOverviewOut,
)
async def get_project_overview(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[GovernanceService, Depends(get_governance_service)],
) -> ProjectOverviewOut:
    return await service.get_project_overview(project_id)


@governance_router.get(
    "/benchmark/dataset",
)
async def get_benchmark_dataset(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[GovernanceService, Depends(get_governance_service)],
) -> dict[str, Any]:
    return await service.get_benchmark_dataset()


@governance_router.post(
    "/benchmark/runs",
    response_model=BenchmarkRunOut,
    status_code=status.HTTP_201_CREATED,
)
async def run_benchmark(
    project_id: int,
    user: Annotated[
        User,
        Depends(require_project_roles(RoleType.SECURITY_CHECKER, RoleType.OPERATOR)),
    ],
    service: Annotated[GovernanceService, Depends(get_governance_service)],
    payload: BenchmarkRunRequest | None = None,
) -> BenchmarkRunOut:
    req = payload or BenchmarkRunRequest()
    return await service.run_benchmark(project_id, req.layers, actor=user)


@governance_router.get(
    "/benchmark/runs",
    response_model=list[BenchmarkRunOut],
)
async def list_benchmark_runs(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[GovernanceService, Depends(get_governance_service)],
) -> list[BenchmarkRunOut]:
    return await service.list_benchmark_runs(project_id)


@governance_router.get(
    "/policies",
    response_model=list[SecurityPolicyOut],
)
async def list_security_policies(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[GovernanceService, Depends(get_governance_service)],
) -> list[SecurityPolicyOut]:
    return await service.list_policies(project_id)


@governance_router.post(
    "/policies",
    response_model=SecurityPolicyOut,
    status_code=status.HTTP_201_CREATED,
)
async def evolve_security_policy(
    project_id: int,
    payload: SecurityPolicyCreate,
    user: Annotated[User, Depends(require_project_roles(RoleType.SECURITY_CHECKER))],
    service: Annotated[GovernanceService, Depends(get_governance_service)],
) -> SecurityPolicyOut:
    return await service.evolve_policy(project_id, payload, actor=user)
