"""数据面执行、质量分流、运行监督、SeaTunnel 监控与受管回滚路由。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.execution.schemas import (
    CancelRunRequest,
    DispatchOutboxOut,
    DispatchOutboxRequest,
    ExecuteRunRequest,
    RollbackRequest,
    RunReportOut,
    SeaTunnelOverviewOut,
)
from app.execution.services import ExecutionService
from app.harness.schemas import ExecutionRunOut
from app.iam.dependencies import DBSessionDep, require_project_roles
from app.iam.models import RoleType, User

execution_router = APIRouter(
    prefix="/api/v1/projects/{project_id}/execution",
    tags=["数据面执行与运行监控"],
)

_ALL_PROJECT_ROLES = (
    RoleType.MAKER,
    RoleType.DATA_CHECKER,
    RoleType.SECURITY_CHECKER,
    RoleType.OPERATOR,
    RoleType.AUDITOR,
)


async def get_execution_service(
    request: Request,
    session: DBSessionDep,
) -> ExecutionService:
    resources = request.app.state.resources
    return ExecutionService(
        session,
        secret_provider=resources.secret_provider,
        ed25519=resources.ed25519,
        seatunnel_rest_url=resources.cfg.seatunnel.rest_url,
    )


@execution_router.post(
    "/outbox/dispatch",
    response_model=DispatchOutboxOut,
)
async def dispatch_outbox(
    project_id: int,
    user: Annotated[User, Depends(require_project_roles(RoleType.OPERATOR))],
    service: Annotated[ExecutionService, Depends(get_execution_service)],
    payload: DispatchOutboxRequest | None = None,
) -> DispatchOutboxOut:
    req = payload or DispatchOutboxRequest()
    return await service.dispatch_outbox(project_id, mode=req.mode, actor=user)


@execution_router.post(
    "/runs/{run_id}/execute",
    response_model=ExecutionRunOut,
)
async def execute_run(
    project_id: int,
    run_id: int,
    user: Annotated[User, Depends(require_project_roles(RoleType.OPERATOR))],
    service: Annotated[ExecutionService, Depends(get_execution_service)],
    payload: ExecuteRunRequest | None = None,
) -> ExecutionRunOut:
    req = payload or ExecuteRunRequest()
    if req.mode == "celery":
        from app.execution.tasks import execute_run_task

        execute_run_task.delay(project_id, run_id, req.capability_token)
        report = await service.get_run_report(project_id, run_id)
        return report.execution_run
    return await service.execute_run(
        project_id,
        run_id,
        capability_token=req.capability_token,
        actor=user,
    )


@execution_router.post(
    "/runs/{run_id}/cancel",
    response_model=ExecutionRunOut,
)
async def cancel_run(
    project_id: int,
    run_id: int,
    user: Annotated[User, Depends(require_project_roles(RoleType.OPERATOR))],
    service: Annotated[ExecutionService, Depends(get_execution_service)],
    payload: CancelRunRequest | None = None,
) -> ExecutionRunOut:
    req = payload or CancelRunRequest()
    return await service.cancel_run(project_id, run_id, actor=user, reason=req.reason)


@execution_router.post(
    "/runs/{run_id}/rollback",
    response_model=RunReportOut,
)
async def rollback_run(
    project_id: int,
    run_id: int,
    user: Annotated[User, Depends(require_project_roles(RoleType.OPERATOR))],
    service: Annotated[ExecutionService, Depends(get_execution_service)],
    payload: RollbackRequest | None = None,
) -> RunReportOut:
    req = payload or RollbackRequest()
    return await service.rollback_run(project_id, run_id, actor=user, reason=req.reason)


@execution_router.get(
    "/runs/{run_id}/report",
    response_model=RunReportOut,
)
async def get_run_report(
    project_id: int,
    run_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[ExecutionService, Depends(get_execution_service)],
) -> RunReportOut:
    return await service.get_run_report(project_id, run_id)


@execution_router.get(
    "/seatunnel/overview",
    response_model=SeaTunnelOverviewOut,
)
async def get_seatunnel_overview(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[ExecutionService, Depends(get_execution_service)],
) -> SeaTunnelOverviewOut:
    return await service.get_seatunnel_overview()
