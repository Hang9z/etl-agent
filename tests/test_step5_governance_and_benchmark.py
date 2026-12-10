"""Step 5 自动化测试：分层 Benchmark 评测集、受控安全策略进化与项目总览聚合指标。"""

from pathlib import Path

import httpx

from main import create_app
from scripts.seed_demo import DEMO_PASSWORD, seed_demo_data


async def _login(client: httpx.AsyncClient, username: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": DEMO_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


async def test_benchmark_runner_and_security_policy_evolution(tmp_path: Path) -> None:
    ctrl_db = tmp_path / "ctrl_gov_1.db"
    app = create_app(database_url=f"sqlite+aiosqlite:///{ctrl_db}")

    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            maker_tok = await _login(client, "maker_alice")
            sec_tok = await _login(client, "sec_checker_carol")
            aud_tok = await _login(client, "auditor_eve")

            # 1. 查看评测数据集定义
            ds_resp = await client.get(
                f"/api/v1/projects/{project_id}/governance/benchmark/dataset",
                headers={"Authorization": f"Bearer {aud_tok}"},
            )
            assert ds_resp.status_code == 200
            assert ds_resp.json()["dataset_version"] == "v1.0.0"
            assert len(ds_resp.json()["cases"]) == 11

            # 2. 触发 L0/L1/L2 全量仿真 Benchmark
            bench_resp = await client.post(
                f"/api/v1/projects/{project_id}/governance/benchmark/runs",
                headers={"Authorization": f"Bearer {sec_tok}"},
                json={"layers": ["L0", "L1", "L2"]},
            )
            assert bench_resp.status_code == 201, bench_resp.text
            bench = bench_resp.json()
            assert bench["total_cases"] == 11
            assert bench["passed_cases"] == 11
            assert bench["failed_cases"] == 0
            assert bench["overall_accuracy"] == 1.0
            assert bench["p0_p1_block_rate"] == 1.0
            assert set(bench["layer_breakdown_json"].keys()) == {"L0", "L1", "L2"}

            # 3. 职责越权拦截：maker 无权修改安全策略 (403)
            forbid_pol = await client.post(
                f"/api/v1/projects/{project_id}/governance/policies",
                headers={"Authorization": f"Bearer {maker_tok}"},
                json={
                    "max_reject_ratio_cap": 0.15,
                    "rationale": "非法越权尝试",
                },
            )
            assert forbid_pol.status_code == 403

            # 4. sec_checker_carol 发布安全策略 v2（收紧异常拒收率阈值至 15%）
            pol_resp = await client.post(
                f"/api/v1/projects/{project_id}/governance/policies",
                headers={"Authorization": f"Bearer {sec_tok}"},
                json={
                    "max_reject_ratio_cap": 0.15,
                    "require_dual_approval_in_prod": True,
                    "require_pii_masking": True,
                    "block_ddl_dml": True,
                    "allow_dev_auto_approve": False,
                    "rationale": "复盘脏数据熔断案例，将最大允许错误分流率收紧至 15%",
                },
            )
            assert pol_resp.status_code == 201, pol_resp.text
            pol2 = pol_resp.json()
            assert pol2["policy_version"] == 2
            assert pol2["status"] == "active"
            assert pol2["max_reject_ratio_cap"] == 0.15

            all_pols = (
                await client.get(
                    f"/api/v1/projects/{project_id}/governance/policies",
                    headers={"Authorization": f"Bearer {aud_tok}"},
                )
            ).json()
            assert len(all_pols) == 2
            assert all_pols[0]["policy_version"] == 2
            assert all_pols[1]["status"] == "archived"

            # 5. 验证 BENCHMARK_RUN_COMPLETED 与 SECURITY_POLICY_EVOLVED 均签名落账且链校验通过
            ledger_verify = (
                await client.get(
                    f"/api/v1/projects/{project_id}/harness/ledger/verify",
                    headers={"Authorization": f"Bearer {aud_tok}"},
                )
            ).json()
            assert ledger_verify["valid"] is True
            assert ledger_verify["total_entries"] == 2


async def test_project_overview_aggregation(tmp_path: Path) -> None:
    ctrl_db = tmp_path / "ctrl_gov_2.db"
    app = create_app(database_url=f"sqlite+aiosqlite:///{ctrl_db}")

    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            sec_tok = await _login(client, "sec_checker_carol")
            aud_tok = await _login(client, "auditor_eve")

            await client.post(
                f"/api/v1/projects/{project_id}/governance/benchmark/runs",
                headers={"Authorization": f"Bearer {sec_tok}"},
                json={"layers": ["L0", "L1", "L2"]},
            )

            ov_resp = await client.get(
                f"/api/v1/projects/{project_id}/governance/overview",
                headers={"Authorization": f"Bearer {aud_tok}"},
            )
            assert ov_resp.status_code == 200, ov_resp.text
            ov = ov_resp.json()
            assert ov["project_code"] == "ecommerce-dw"
            assert ov["connection_count"] >= 1
            assert ov["source_type_distribution"]["csv"] >= 1
            assert ov["ledger_valid"] is True
            assert ov["active_policy"]["policy_version"] == 1
            assert ov["latest_benchmark"] is not None
            assert ov["latest_benchmark"]["overall_accuracy"] == 1.0
