"""Step 1 自动化测试：认证鉴权、多租户 RBAC、凭据零明文与只读脱敏元数据探查。"""

import sqlite3
from pathlib import Path

import httpx
from sqlalchemy import select

from app.assets.models import DataConnection, MetadataProfile, SensitivityLevel
from main import create_app
from scripts.seed_demo import DEMO_PASSWORD, DEMO_USERS, seed_demo_data


async def _login(client: httpx.AsyncClient, username: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": DEMO_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


async def test_iam_auth_rbac_and_tenant_isolation(tmp_path: Path) -> None:
    db_file = tmp_path / "control_iam.db"
    app = create_app(database_url=f"sqlite+aiosqlite:///{db_file}")

    async with app.router.lifespan_context(app):
        resources = app.state.resources
        project_id = await seed_demo_data(resources.db)
        # 再次调用验证幂等性
        project_id_2 = await seed_demo_data(resources.db)
        assert project_id == project_id_2

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            # 1. 健康检查 & demo 用户列表
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"

            demo_resp = await client.get("/api/v1/auth/demo-users")
            assert demo_resp.status_code == 200
            assert len(demo_resp.json()) == len(DEMO_USERS)

            # 2. 未携带 token 访问受保护接口返回 401 problem+json
            unauth = await client.get("/api/v1/auth/me")
            assert unauth.status_code == 401
            assert unauth.headers["content-type"].startswith("application/problem+json")

            # 3. 五类角色均可登录并校验 /me
            tokens: dict[str, str] = {}
            for username, _, _, _ in DEMO_USERS:
                tokens[username] = await _login(client, username)
                me = await client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {tokens[username]}"},
                )
                assert me.status_code == 200
                assert me.json()["username"] == username
                assert "password_hash" not in me.json()

            # 4. 越权角色拦截：auditor 无权新建数据源连接 (403)
            forbid = await client.post(
                f"/api/v1/projects/{project_id}/connections",
                headers={"Authorization": f"Bearer {tokens['auditor_eve']}"},
                json={
                    "name": "forbidden_conn",
                    "source_type": "csv",
                    "config": {"path": "samples/orders_users_sample.csv"},
                },
            )
            assert forbid.status_code == 403

            # 5. 多租户跨项目隔离：maker 新建另一个项目，bob 不是新项目成员，访问新项目返回 403
            new_proj = await client.post(
                "/api/v1/projects",
                headers={"Authorization": f"Bearer {tokens['maker_alice']}"},
                json={
                    "code": "isolated-finance",
                    "name": "隔离财务项目",
                    "environment": "prod",
                },
            )
            assert new_proj.status_code == 201
            isolated_id = new_proj.json()["id"]

            cross_access = await client.get(
                f"/api/v1/projects/{isolated_id}/connections",
                headers={"Authorization": f"Bearer {tokens['data_checker_bob']}"},
            )
            assert cross_access.status_code == 403


async def test_zero_plaintext_secret_and_masked_profiling(tmp_path: Path) -> None:
    db_file = tmp_path / "control_assets.db"
    biz_sqlite = tmp_path / "biz_oltp.db"

    # 构造带主键和敏感 PII 列的临时业务 SQLite 库模拟真实数据库源
    with sqlite3.connect(biz_sqlite) as raw_conn:
        raw_conn.execute(
            """
            CREATE TABLE biz_users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                phone TEXT NOT NULL,
                id_card TEXT NOT NULL,
                email TEXT NOT NULL,
                city TEXT NOT NULL
            )
            """
        )
        raw_conn.execute(
            """
            INSERT INTO biz_users VALUES
            (1001, 'zhangwei', '13812345678', '110101199003071234', 'zhangwei@example.com', '北京'),
            (1002, 'lina', '13987654321', '310104199208152345', 'lina@example.com', '上海')
            """
        )
        raw_conn.commit()

    app = create_app(database_url=f"sqlite+aiosqlite:///{db_file}")

    async with app.router.lifespan_context(app):
        resources = app.state.resources
        project_id = await seed_demo_data(resources.db)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            token = await _login(client, "maker_alice")
            headers = {"Authorization": f"Bearer {token}"}

            # 1. 测试样例 CSV 探查与脱敏
            conns = await client.get(
                f"/api/v1/projects/{project_id}/connections", headers=headers
            )
            assert conns.status_code == 200
            csv_conn = conns.json()[0]

            csv_test = await client.post(
                f"/api/v1/projects/{project_id}/connections/{csv_conn['id']}/test",
                headers=headers,
            )
            assert csv_test.status_code == 200
            assert csv_test.json()["ok"] is True

            csv_profile = await client.post(
                f"/api/v1/projects/{project_id}/connections/{csv_conn['id']}/profile",
                headers=headers,
                json={"asset_name": "orders_users_sample.csv", "sample_limit": 5},
            )
            assert csv_profile.status_code == 201
            csv_body = csv_profile.json()
            assert csv_body["approx_row_count"] == 10
            assert len(csv_body["masked_samples"]) == 5

            csv_dump = csv_profile.text
            assert "13812345678" not in csv_dump
            assert "110101199003071234" not in csv_dump
            assert "zhangwei@example.com" not in csv_dump
            assert "138****5678" in csv_dump

            # 2. 创建带敏感密码的连接，校验响应与控制面库中无明文密码
            secret_plain = "SuperSecretPass!2026"
            created = await client.post(
                f"/api/v1/projects/{project_id}/connections",
                headers=headers,
                json={
                    "name": "biz_sqlite_src",
                    "source_type": "sqlite",
                    "config": {"database": str(biz_sqlite), "password": secret_plain},
                    "secret": secret_plain,
                    "description": "模拟业务源库",
                },
            )
            assert created.status_code == 201
            conn_out = created.json()
            assert conn_out["has_secret"] is True
            assert "secret_ref" not in conn_out
            assert secret_plain not in created.text

            # 核查控制面底层记录：密码已加密成 fernet: 密文，config_json 无 password
            async with resources.db.session() as session:
                db_conn = await session.get(DataConnection, conn_out["id"])
                assert db_conn is not None
                assert db_conn.secret_ref is not None
                assert db_conn.secret_ref.startswith("fernet:")
                assert secret_plain not in db_conn.secret_ref
                assert "password" not in db_conn.config_json

            # 3. 连通性、表枚举与只读探查业务库
            test_resp = await client.post(
                f"/api/v1/projects/{project_id}/connections/{conn_out['id']}/test",
                headers=headers,
            )
            assert test_resp.status_code == 200
            assert test_resp.json()["ok"] is True

            assets_resp = await client.get(
                f"/api/v1/projects/{project_id}/connections/{conn_out['id']}/assets",
                headers=headers,
            )
            assert assets_resp.status_code == 200
            assert assets_resp.json() == ["biz_users"]

            prof_resp = await client.post(
                f"/api/v1/projects/{project_id}/connections/{conn_out['id']}/profile",
                headers=headers,
                json={"asset_name": "biz_users", "sample_limit": 20},
            )
            assert prof_resp.status_code == 201
            prof_data = prof_resp.json()
            assert prof_data["approx_row_count"] == 2

            cols = {c["name"]: c for c in prof_data["schema_columns"]}
            assert cols["user_id"]["is_primary_key"] is True
            assert cols["phone"]["sensitivity_level"] == SensitivityLevel.L3_CONFIDENTIAL
            assert cols["id_card"]["sensitivity_level"] == SensitivityLevel.L4_RESTRICTED
            assert cols["email"]["sensitivity_level"] == SensitivityLevel.L3_CONFIDENTIAL

            # 核查接口响应及控制面落库均零明文泄露
            assert "13812345678" not in prof_resp.text
            assert "110101199003071234" not in prof_resp.text
            assert "zhangwei@example.com" not in prof_resp.text

            async with resources.db.session() as session:
                saved_profile = await session.scalar(
                    select(MetadataProfile).where(MetadataProfile.id == prof_data["id"])
                )
                assert saved_profile is not None
                serialized = str(saved_profile.masked_samples_json)
                assert "13812345678" not in serialized
                assert "110101199003071234" not in serialized
                assert "zhangwei@example.com" not in serialized
                assert "138****5678" in serialized
