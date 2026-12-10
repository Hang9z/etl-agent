"""IAM 认证与多租户 RBAC 业务服务。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.iam.errors import (
    AuthenticationError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from app.iam.models import Project, ProjectMember, RoleType, User
from app.iam.repositories import IAMRepository
from app.iam.schemas import (
    DemoUserOut,
    LoginResponse,
    MemberAssignRequest,
    MemberOut,
    ProjectCreate,
    ProjectOut,
    UserBriefOut,
    UserOut,
    UserRoleBinding,
)
from app.shared.security.auth import create_access_token, verify_password


class IAMService:
    """认证、项目租户与角色权限管理服务。"""

    def __init__(
        self,
        session: AsyncSession,
        *,
        jwt_secret: str,
        jwt_expire_minutes: int,
    ) -> None:
        self._session = session
        self._repo = IAMRepository(session)
        self._jwt_secret = jwt_secret
        self._jwt_expire_minutes = jwt_expire_minutes

    async def _build_user_out(self, user: User) -> UserOut:
        bindings = await self._repo.list_user_role_bindings(user.id)
        return UserOut(
            id=user.id,
            username=user.username,
            email=user.email,
            display_name=user.display_name,
            is_active=user.is_active,
            roles=[
                UserRoleBinding(
                    project_id=proj.id,
                    project_code=proj.code,
                    project_name=proj.name,
                    role=RoleType(role),
                )
                for proj, role in bindings
            ],
        )

    async def login(self, username: str, password: str) -> LoginResponse:
        user = await self._repo.get_user_by_username(username)
        if user is None or not verify_password(password, user.password_hash):
            raise AuthenticationError(detail="用户名或密码错误")
        if not user.is_active:
            raise ForbiddenError(detail="当前账号已被停用")

        token = create_access_token(
            subject=str(user.id),
            username=user.username,
            secret=self._jwt_secret,
            expire_minutes=self._jwt_expire_minutes,
        )
        user_out = await self._build_user_out(user)
        return LoginResponse(access_token=token, user=user_out)

    async def get_user_profile(self, user: User) -> UserOut:
        return await self._build_user_out(user)

    async def list_demo_users(self) -> list[DemoUserOut]:
        users = await self._repo.list_users()
        result: list[DemoUserOut] = []
        for user in users:
            bindings = await self._repo.list_user_role_bindings(user.id)
            roles_str = ", ".join(sorted({role for _, role in bindings})) or "unassigned"
            result.append(
                DemoUserOut(
                    username=user.username,
                    display_name=user.display_name,
                    role_summary=roles_str,
                )
            )
        return result

    async def list_assignable_users(self) -> list[UserBriefOut]:
        users = await self._repo.list_users()
        return [UserBriefOut.model_validate(u) for u in users if u.is_active]

    async def list_projects(self, user_id: int) -> list[ProjectOut]:
        projects = await self._repo.list_user_projects(user_id)
        return [ProjectOut.model_validate(item) for item in projects]

    async def create_project(
        self, payload: ProjectCreate, *, creator: User
    ) -> ProjectOut:
        existing = await self._repo.get_project_by_code(payload.code)
        if existing is not None:
            raise ConflictError(detail=f"项目编码已存在: {payload.code}")

        project = Project(
            code=payload.code,
            name=payload.name,
            description=payload.description,
            environment=payload.environment.value,
        )
        await self._repo.create_project(project)
        await self._repo.add_member(
            ProjectMember(
                project_id=project.id,
                user_id=creator.id,
                role=RoleType.MAKER.value,
            )
        )
        await self._session.commit()
        return ProjectOut.model_validate(project)

    async def list_members(self, project_id: int) -> list[MemberOut]:
        project = await self._repo.get_project_by_id(project_id)
        if project is None:
            raise NotFoundError(detail=f"项目不存在: {project_id}")
        rows = await self._repo.list_project_members(project_id)
        return [
            MemberOut(
                id=member.id,
                project_id=member.project_id,
                user_id=member.user_id,
                username=user.username,
                display_name=user.display_name,
                role=RoleType(member.role),
                created_at=member.created_at,
            )
            for member, user in rows
        ]

    async def assign_member(
        self, project_id: int, payload: MemberAssignRequest
    ) -> MemberOut:
        project = await self._repo.get_project_by_id(project_id)
        if project is None:
            raise NotFoundError(detail=f"项目不存在: {project_id}")

        target_user = await self._repo.get_user_by_id(payload.user_id)
        if target_user is None:
            raise NotFoundError(detail=f"用户不存在: {payload.user_id}")

        existing = await self._repo.get_member_binding(
            project_id, payload.user_id, payload.role.value
        )
        if existing is not None:
            raise ConflictError(detail="该用户已在此项目中持有相同角色")

        current_roles = await self._repo.get_member_roles(project_id, payload.user_id)
        notice: str | None = None
        if current_roles and (
            RoleType.MAKER.value in current_roles
            or payload.role == RoleType.MAKER
        ):
            notice = "提示：同一用户兼任多角色时，在提交与审批阶段仍将受四眼职责分离规则强拦截（禁止自批）"

        member = await self._repo.add_member(
            ProjectMember(
                project_id=project_id,
                user_id=payload.user_id,
                role=payload.role.value,
            )
        )
        await self._session.commit()
        return MemberOut(
            id=member.id,
            project_id=member.project_id,
            user_id=member.user_id,
            username=target_user.username,
            display_name=target_user.display_name,
            role=RoleType(member.role),
            created_at=member.created_at,
            separation_notice=notice,
        )

    async def remove_member(self, project_id: int, member_id: int) -> None:
        project = await self._repo.get_project_by_id(project_id)
        if project is None:
            raise NotFoundError(detail=f"项目不存在: {project_id}")
        deleted = await self._repo.delete_member(project_id, member_id)
        if deleted is None:
            raise NotFoundError(detail=f"项目成员绑定不存在: {member_id}")
        await self._session.commit()
