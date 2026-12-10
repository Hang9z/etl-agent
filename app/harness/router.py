"""Agent Harness 安全执行内核路由：Prepare -> Approve -> Commit、Tool Broker 与 Evidence Ledger。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.harness.schemas import (
    ApprovalDecisionRequest,
    BrokerConsumeOut,
    BrokerConsumeRequest,
    CommitPreparationRequest,
    CommitResultOut,
    EvidenceLedgerEntryOut,
    ExecutionRunOut,
    LedgerVerifyOut,
    OutboxEventOut,
    PreparationCreate,
    PreparationOut,
    PublicKeyOut,
)
from app.harness.services import HarnessService
from app.iam.dependencies import DBSessionDep, require_project_roles
from app.iam.models import RoleType, User

harness_router = APIRouter(
    prefix="/api/v1/projects/{project_id}/harness",
    tags=["Harness 安全执行内核"],
)

_ALL_PROJECT_ROLES = (
    RoleType.MAKER,
    RoleType.DATA_CHECKER,
    RoleType.SECURITY_CHECKER,
    RoleType.OPERATOR,
    RoleType.AUDITOR,
)


async def get_harness_service(
    request: Request,
    session: DBSessionDep,
) -> HarnessService:
    resources = request.app.state.resources
    return HarnessService(session, resources.ed25519)


@harness_router.post(
    "/preparations",
    response_model=PreparationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_preparation(
    project_id: int,
    payload: PreparationCreate,
    user: Annotated[
        User, Depends(require_project_roles(RoleType.MAKER, RoleType.OPERATOR))
    ],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> PreparationOut:
    return await service.prepare(project_id, payload, user=user)


@harness_router.get(
    "/preparations",
    response_model=list[PreparationOut],
)
async def list_preparations(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> list[PreparationOut]:
    return await service.list_preparations(project_id)


@harness_router.get(
    "/preparations/{prep_id}",
    response_model=PreparationOut,
)
async def get_preparation(
    project_id: int,
    prep_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> PreparationOut:
    return await service.get_preparation(project_id, prep_id)


@harness_router.post(
    "/preparations/{prep_id}/approve",
    response_model=PreparationOut,
)
async def approve_preparation(
    project_id: int,
    prep_id: int,
    payload: ApprovalDecisionRequest,
    user: Annotated[
        User,
        Depends(
            require_project_roles(RoleType.DATA_CHECKER, RoleType.SECURITY_CHECKER)
        ),
    ],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> PreparationOut:
    return await service.approve(project_id, prep_id, payload, user=user)


@harness_router.post(
    "/preparations/{prep_id}/commit",
    response_model=CommitResultOut,
    status_code=status.HTTP_201_CREATED,
)
async def commit_preparation(
    project_id: int,
    prep_id: int,
    user: Annotated[User, Depends(require_project_roles(RoleType.OPERATOR))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
    payload: CommitPreparationRequest | None = None,
) -> CommitResultOut:
    return await service.commit(
        project_id,
        prep_id,
        payload or CommitPreparationRequest(),
        user=user,
    )


@harness_router.post(
    "/broker/consume",
    response_model=BrokerConsumeOut,
)
async def consume_broker_capability(
    project_id: int,
    payload: BrokerConsumeRequest,
    _user: Annotated[User, Depends(require_project_roles(RoleType.OPERATOR))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> BrokerConsumeOut:
    return await service.consume_capability(project_id, payload)


@harness_router.get(
    "/runs",
    response_model=list[ExecutionRunOut],
)
async def list_execution_runs(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> list[ExecutionRunOut]:
    return await service.list_runs(project_id)


@harness_router.get(
    "/runs/{run_id}",
    response_model=ExecutionRunOut,
)
async def get_execution_run(
    project_id: int,
    run_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> ExecutionRunOut:
    return await service.get_run(project_id, run_id)


@harness_router.get(
    "/outbox",
    response_model=list[OutboxEventOut],
)
async def list_outbox_events(
    project_id: int,
    _user: Annotated[
        User,
        Depends(
            require_project_roles(
                RoleType.OPERATOR, RoleType.AUDITOR, RoleType.SECURITY_CHECKER
            )
        ),
    ],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> list[OutboxEventOut]:
    return await service.list_outbox(project_id)


@harness_router.get(
    "/ledger",
    response_model=list[EvidenceLedgerEntryOut],
)
async def list_evidence_ledger(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> list[EvidenceLedgerEntryOut]:
    return await service.list_ledger(project_id)


@harness_router.get(
    "/ledger/verify",
    response_model=LedgerVerifyOut,
)
async def verify_evidence_ledger(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> LedgerVerifyOut:
    return await service.verify_ledger(project_id)


@harness_router.get(
    "/public-key",
    response_model=PublicKeyOut,
)
async def get_harness_public_key(
    project_id: int,
    _user: Annotated[User, Depends(require_project_roles(*_ALL_PROJECT_ROLES))],
    service: Annotated[HarnessService, Depends(get_harness_service)],
) -> PublicKeyOut:
    return service.get_public_key()
