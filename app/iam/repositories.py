"""IAM 数据访问仓储层。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.iam.models import Project, ProjectMember, User


class IAMRepository:
    """封装 User / Project / ProjectMember 的持久化读写。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_user_by_id(self, user_id: int) -> User | None:
        return await self._session.get(User, user_id)

    async def get_user_by_username(self, username: str) -> User | None:
        return await self._session.scalar(
            select(User).where(User.username == username)
        )

    async def list_users(self) -> list[User]:
        res = await self._session.scalars(select(User).order_by(User.id))
        return list(res.all())

    async def create_user(self, user: User) -> User:
        self._session.add(user)
        await self._session.flush()
        return user

    async def get_project_by_id(self, project_id: int) -> Project | None:
        return await self._session.get(Project, project_id)

    async def get_project_by_code(self, code: str) -> Project | None:
        return await self._session.scalar(
            select(Project).where(Project.code == code)
        )

    async def create_project(self, project: Project) -> Project:
        self._session.add(project)
        await self._session.flush()
        return project

    async def list_user_projects(self, user_id: int) -> list[Project]:
        stmt = (
            select(Project)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user_id)
            .distinct()
            .order_by(Project.id)
        )
        res = await self._session.scalars(stmt)
        return list(res.all())

    async def list_user_role_bindings(
        self, user_id: int
    ) -> list[tuple[Project, str]]:
        stmt = (
            select(Project, ProjectMember.role)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user_id)
            .order_by(Project.id, ProjectMember.role)
        )
        res = await self._session.execute(stmt)
        return [(row[0], row[1]) for row in res.all()]

    async def get_member_roles(self, project_id: int, user_id: int) -> set[str]:
        stmt = select(ProjectMember.role).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
        res = await self._session.scalars(stmt)
        return set(res.all())

    async def get_member_binding(
        self, project_id: int, user_id: int, role: str
    ) -> ProjectMember | None:
        stmt = select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
            ProjectMember.role == role,
        )
        return await self._session.scalar(stmt)

    async def add_member(self, member: ProjectMember) -> ProjectMember:
        self._session.add(member)
        await self._session.flush()
        return member

    async def delete_member(
        self, project_id: int, member_id: int
    ) -> ProjectMember | None:
        member = await self._session.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.id == member_id,
            )
        )
        if member is None:
            return None
        await self._session.delete(member)
        await self._session.flush()
        return member

    async def list_project_members(
        self, project_id: int
    ) -> list[tuple[ProjectMember, User]]:
        stmt = (
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .where(ProjectMember.project_id == project_id)
            .order_by(ProjectMember.id)
        )
        res = await self._session.execute(stmt)
        return [(row[0], row[1]) for row in res.all()]
