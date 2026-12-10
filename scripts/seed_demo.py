"""幂等初始化五角色演示账号、默认项目与样例数据源。"""

from app.assets import models as _assets_models  # noqa: F401
from app.assets.models import DataConnection, SourceType
from app.assets.repositories import AssetsRepository
from app.iam import models as _iam_models  # noqa: F401
from app.iam.models import EnvironmentType, Project, ProjectMember, RoleType, User
from app.iam.repositories import IAMRepository
from app.shared.async_runtime import run_async
from app.shared.clients.db_manager import DatabaseManager
from app.shared.config.app_config import get_cfg
from app.shared.database.base import ControlPlaneBase
from app.shared.security.auth import hash_password

DEMO_PASSWORD = "Demo@123456"

DEMO_USERS: list[tuple[str, str, str, RoleType]] = [
    ("maker_alice", "alice@etl-agent.local", "Alice (数据工程师 Maker)", RoleType.MAKER),
    ("data_checker_bob", "bob@etl-agent.local", "Bob (数据审批人 Checker1)", RoleType.DATA_CHECKER),
    ("sec_checker_carol", "carol@etl-agent.local", "Carol (安全审批人 Checker2)", RoleType.SECURITY_CHECKER),
    ("operator_dave", "dave@etl-agent.local", "Dave (系统操作员 Operator)", RoleType.OPERATOR),
    ("auditor_eve", "eve@etl-agent.local", "Eve (审计人员 Auditor)", RoleType.AUDITOR),
]


async def seed_demo_data(db: DatabaseManager) -> int:
    """幂等写入默认项目、五角色成员与本地 CSV 示例数据源，返回项目 ID。"""
    await db.init_tables()
    async with db.session() as session:
        iam_repo = IAMRepository(session)
        assets_repo = AssetsRepository(session)

        project = await iam_repo.get_project_by_code("ecommerce-dw")
        if project is None:
            project = await iam_repo.create_project(
                Project(
                    code="ecommerce-dw",
                    name="电商核心数仓集成项目",
                    description="演示 MySQL -> Doris 宽表增量同步与 Harness 四眼治理",
                    environment=EnvironmentType.PROD.value,
                )
            )

        maker_id: int | None = None
        for username, email, display_name, role in DEMO_USERS:
            user = await iam_repo.get_user_by_username(username)
            if user is None:
                user = await iam_repo.create_user(
                    User(
                        username=username,
                        email=email,
                        display_name=display_name,
                        password_hash=hash_password(DEMO_PASSWORD),
                        is_active=True,
                    )
                )
            if role == RoleType.MAKER:
                maker_id = user.id

            existing_member = await iam_repo.get_member_binding(
                project.id, user.id, role.value
            )
            if existing_member is None:
                await iam_repo.add_member(
                    ProjectMember(
                        project_id=project.id,
                        user_id=user.id,
                        role=role.value,
                    )
                )

        sample_conn = await assets_repo.get_connection_by_name(
            project.id, "sample_orders_users_csv"
        )
        if sample_conn is None and maker_id is not None:
            await assets_repo.create_connection(
                DataConnection(
                    project_id=project.id,
                    name="sample_orders_users_csv",
                    source_type=SourceType.CSV.value,
                    config_json={"path": "samples/orders_users_sample.csv"},
                    secret_ref=None,
                    description="本地电商订单与脱敏用户样例 CSV",
                    created_by=maker_id,
                )
            )

        await session.commit()
        return project.id


async def _main() -> None:
    cfg = get_cfg()
    db = DatabaseManager(cfg.database_url.get_secret_value(), ControlPlaneBase)
    try:
        project_id = await seed_demo_data(db)
        print(f"Seeded demo project id={project_id}, 5 role users (password={DEMO_PASSWORD})")
    finally:
        await db.close()


if __name__ == "__main__":
    run_async(_main())
