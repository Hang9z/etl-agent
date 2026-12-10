"""Step 6 自动化测试：2.8 规范全量对齐验证（SeaTunnel REST、Dry-Run、增量水位线、预警、ClickHouse/S3/CSV、凭据轮转与成员管理）。"""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from app.assets.connectors import ClickHouseIntrospector, S3MinioIntrospector
from app.assets.models import DataConnection, SourceType
from app.execution.runner import DataPlaneRunner
from app.execution.seatunnel_client import SeaTunnelClient
from app.execution.supervision import RuntimeSupervisor
from app.harness.models import ExecutionStatus
from app.shared.security.secrets import FernetDBSecretProvider
from app.studio.contracts import EtlPlan
from main import create_app
from scripts.seed_demo import DEMO_PASSWORD, seed_demo_data


async def _login(client: httpx.AsyncClient, username: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": DEMO_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


async def test_seatunnel_rest_submit_poll_and_supervision_abort() -> None:
    stopped_jobs: list[str] = []
    poll_count = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        path = request.url.path
        if path.endswith("/overview"):
            return httpx.Response(200, json={"projectVersion": "2.3.8"})
        if path.endswith("/submit-job"):
            return httpx.Response(200, json={"jobId": "9001", "jobName": "test-job"})
        if path.endswith("/job-info/9001"):
            poll_count += 1
            if poll_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "jobId": "9001",
                        "jobStatus": "RUNNING",
                        "metrics": {"readRowCount": 500, "writeRowCount": 500, "writeBytes": 4096},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "jobId": "9001",
                    "jobStatus": "FINISHED",
                    "metrics": {"readRowCount": 500, "writeRowCount": 500, "writeBytes": 4096},
                },
            )
        if path.endswith("/stop-job"):
            body = json.loads(request.content.decode("utf-8"))
            stopped_jobs.append(str(body["jobId"]))
            return httpx.Response(200, json={"jobId": body["jobId"]})
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    client = SeaTunnelClient("http://seatunnel.mock:5801", transport=transport)
    sub = await client.submit_job({"env": {"job.mode": "BATCH"}})
    assert sub["jobId"] == "9001"
    res_ok = await client.wait_for_job("9001", poll_interval=0.01, max_wait_seconds=2.0)
    assert res_ok["jobStatus"] == "FINISHED"
    assert stopped_jobs == []

    # 测试 DataPlaneRunner 在线提交 SeaTunnel 并由监督回调中断超限作业
    plan = EtlPlan.model_validate(
        {
            "name": "st-remote-abort",
            "source_connection_id": 1,
            "target_connection_id": 2,
            "source_tables": ["orders"],
            "target_table": "dws_orders",
            "shadow_table": "dws_orders__shadow",
            "primary_keys": ["order_id"],
            "field_mappings": [
                {"source_table": "orders", "source_column": "order_id", "target_column": "order_id"}
            ],
            "quality_contract": {"error_table": "dws_orders__error", "max_reject_ratio": 0.2, "rules": []},
            "supervision_contract": {"max_read_rows": 100, "max_write_bytes": 100000, "max_duration_seconds": 60},
        }
    )
    poll_count = 0
    src_conn = DataConnection(
        id=1,
        project_id=1,
        name="mysql_src",
        source_type="mysql",
        config_json={"host": "127.0.0.1", "port": 3306, "user": "r", "database": "db"},
        secret_ref=None,
        created_by=1,
    )
    tgt_conn = DataConnection(
        id=2,
        project_id=1,
        name="doris_tgt",
        source_type="doris",
        config_json={"host": "127.0.0.1", "port": 9030, "user": "w", "database": "dw"},
        secret_ref=None,
        created_by=1,
    )
    runner = DataPlaneRunner(FernetDBSecretProvider("2wS9J4b8vP3nL6kM1qR5tY8uZ0xC7eA4fG2hJ9kL3mN="))
    outcome = await runner.execute_run(
        plan,
        'env { job.mode = "BATCH" }\nsource { Jdbc { url = "x" } }\nsink { Doris { table = "dws_orders__shadow" } }\n',
        src_conn,
        tgt_conn,
        run_id=77,
        seatunnel_client=SeaTunnelClient("http://seatunnel.mock:5801", transport=transport),
    )
    assert outcome.status == ExecutionStatus.ABORTED
    assert outcome.seatunnel_job_id == "9001"
    assert outcome.metrics["execution_engine_mode"] == "seatunnel_zeta_rest"
    assert stopped_jobs == ["9001"]
    assert outcome.diagnosis is not None


async def test_langgraph_dry_run_and_schedule_cron_freeze(tmp_path: Path) -> None:
    ctrl_db = tmp_path / "ctrl_dry.db"
    src_db = tmp_path / "src_dry.db"
    tgt_db = tmp_path / "tgt_dry.db"

    with sqlite3.connect(src_db) as conn:
        conn.execute(
            "CREATE TABLE orders (order_id INTEGER PRIMARY KEY, phone TEXT, order_amount REAL, updated_at TEXT)"
        )
        conn.execute("INSERT INTO orders VALUES (1, '13812345678', 120.0, '2026-12-01 10:00:00')")
        conn.execute("INSERT INTO orders VALUES (2, '13987654321', -5.0, '2026-12-01 10:05:00')")
        conn.commit()

    with sqlite3.connect(tgt_db) as conn:
        conn.execute(
            "CREATE TABLE dws_orders (order_id INTEGER PRIMARY KEY, phone TEXT, order_amount REAL, updated_at TEXT)"
        )
        conn.commit()

    class _DryRunLLM:
        async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
            sys_text = str(messages[0].content)
            if "解析用户的自然语言 ETL 需求" in sys_text:
                return SimpleNamespace(
                    content=json.dumps(
                        {
                            "sync_mode": "incremental",
                            "write_mode": "shadow_swap",
                            "primary_keys": ["order_id"],
                            "dedup_strategy": "unique_key_upsert",
                            "watermark_column": "updated_at",
                            "pii_policy": "mask",
                            "missing_params": [],
                        }
                    )
                )
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "name": "dry-run-sync",
                        "source_tables": ["orders"],
                        "target_table": "dws_orders",
                        "shadow_table": "dws_orders__shadow",
                        "sync_mode": "incremental",
                        "write_mode": "shadow_swap",
                        "primary_keys": ["order_id"],
                        "dedup_strategy": "unique_key_upsert",
                        "watermark_column": "updated_at",
                        "join_sql": "SELECT order_id, phone, order_amount, updated_at FROM orders",
                        "field_mappings": [
                            {"source_table": "orders", "source_column": "order_id", "target_column": "order_id", "source_type": "INTEGER", "target_type": "INTEGER"},
                            {"source_table": "orders", "source_column": "phone", "target_column": "phone", "source_type": "TEXT", "target_type": "TEXT", "masking_rule": "phone_mask"},
                            {"source_table": "orders", "source_column": "order_amount", "target_column": "order_amount", "source_type": "REAL", "target_type": "REAL"},
                            {"source_table": "orders", "source_column": "updated_at", "target_column": "updated_at", "source_type": "TEXT", "target_type": "TEXT"},
                        ],
                        "quality_contract": {
                            "error_table": "dws_orders__error",
                            "max_reject_ratio": 0.5,
                            "rules": [
                                {
                                    "rule_id": "pos_amt",
                                    "column": "order_amount",
                                    "rule_type": "range",
                                    "expression": "order_amount > 0",
                                    "error_code": "ERR_NEG_AMT",
                                }
                            ],
                        },
                    }
                )
            )

    app = create_app(database_url=f"sqlite+aiosqlite:///{ctrl_db}", llm=_DryRunLLM())
    async with app.router.lifespan_context(app):
        pid = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            tok = await _login(client, "maker_alice")
            h = {"Authorization": f"Bearer {tok}"}
            src_id = (
                await client.post(
                    f"/api/v1/projects/{pid}/connections",
                    headers=h,
                    json={"name": "s_dry", "source_type": "sqlite", "config": {"path": str(src_db), "user": "r"}},
                )
            ).json()["id"]
            tgt_id = (
                await client.post(
                    f"/api/v1/projects/{pid}/connections",
                    headers=h,
                    json={"name": "t_dry", "source_type": "sqlite", "config": {"path": str(tgt_db), "user": "w"}},
                )
            ).json()["id"]
            p_src = (
                await client.post(
                    f"/api/v1/projects/{pid}/connections/{src_id}/profile",
                    headers=h,
                    json={"asset_name": "orders"},
                )
            ).json()["id"]
            p_tgt = (
                await client.post(
                    f"/api/v1/projects/{pid}/connections/{tgt_id}/profile",
                    headers=h,
                    json={"asset_name": "dws_orders"},
                )
            ).json()["id"]

            ds_resp = await client.post(
                f"/api/v1/projects/{pid}/studio/sessions",
                headers=h,
                json={
                    "pipeline_name": "dry-run-sync",
                    "user_prompt": "同步 orders 到 dws_orders",
                    "source_connection_id": src_id,
                    "target_connection_id": tgt_id,
                    "source_profile_ids": [p_src],
                    "target_profile_id": p_tgt,
                    "schedule_cron": "*/15 * * * *",
                },
            )
            assert ds_resp.status_code == 201, ds_resp.text
            ds = ds_resp.json()
            assert ds["status"] == "ready_to_freeze"
            dry = ds["dry_run_report"]
            assert dry is not None
            assert dry["executed"] is True
            assert dry["sample_rows_checked"] == 2
            assert dry["valid_rows"] == 1
            assert dry["rejected_rows"] == 1
            assert dry["error_code_counts"] == {"ERR_NEG_AMT": 1}

            # 验证试运行对目标库零副作用
            with sqlite3.connect(tgt_db) as conn:
                cnt = conn.execute("SELECT COUNT(*) FROM dws_orders").fetchone()[0]
                assert cnt == 0

            fr = await client.post(
                f"/api/v1/projects/{pid}/studio/sessions/{ds['id']}/freeze",
                headers=h,
                json={"schedule_cron": "0 2 * * *"},
            )
            assert fr.status_code == 201
            assert fr.json()["schedule_cron"] == "0 2 * * *"


async def test_supervision_warning_and_incremental_watermark_merge(tmp_path: Path) -> None:
    ctrl_db = tmp_path / "ctrl_wm.db"
    src_db = tmp_path / "src_wm.db"
    tgt_db = tmp_path / "tgt_wm.db"

    with sqlite3.connect(src_db) as conn:
        conn.execute(
            "CREATE TABLE orders (order_id INTEGER PRIMARY KEY, amount REAL, updated_at TEXT)"
        )
        for idx in range(1, 8):
            conn.execute(
                "INSERT INTO orders VALUES (?, ?, ?)",
                (idx, 100.0 + idx, f"2026-12-01 10:0{idx}:00"),
            )
        conn.execute("INSERT INTO orders VALUES (8, -10.0, '2026-12-01 10:00:30')")
        conn.commit()

    with sqlite3.connect(tgt_db) as conn:
        conn.execute(
            "CREATE TABLE dws_orders (order_id INTEGER PRIMARY KEY, amount REAL, updated_at TEXT)"
        )
        conn.commit()

    class _WmLLM:
        async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
            sys_text = str(messages[0].content)
            if "解析用户的自然语言 ETL 需求" in sys_text:
                return SimpleNamespace(
                    content=json.dumps(
                        {
                            "sync_mode": "incremental",
                            "write_mode": "shadow_swap",
                            "primary_keys": ["order_id"],
                            "dedup_strategy": "unique_key_upsert",
                            "watermark_column": "updated_at",
                            "pii_policy": "mask",
                            "missing_params": [],
                        }
                    )
                )
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "name": "wm-incremental-sync",
                        "source_tables": ["orders"],
                        "target_table": "dws_orders",
                        "shadow_table": "dws_orders__shadow",
                        "sync_mode": "incremental",
                        "write_mode": "shadow_swap",
                        "primary_keys": ["order_id"],
                        "dedup_strategy": "unique_key_upsert",
                        "watermark_column": "updated_at",
                        "join_sql": "SELECT order_id, amount, updated_at FROM orders WHERE updated_at > :watermark",
                        "field_mappings": [
                            {"source_table": "orders", "source_column": "order_id", "target_column": "order_id", "source_type": "INTEGER", "target_type": "INTEGER"},
                            {"source_table": "orders", "source_column": "amount", "target_column": "amount", "source_type": "REAL", "target_type": "REAL"},
                            {"source_table": "orders", "source_column": "updated_at", "target_column": "updated_at", "source_type": "TEXT", "target_type": "TEXT"},
                        ],
                        "quality_contract": {
                            "error_table": "dws_orders__error",
                            "max_reject_ratio": 0.15,
                            "rules": [
                                {
                                    "rule_id": "amt_pos",
                                    "column": "amount",
                                    "rule_type": "range",
                                    "expression": "amount > 0",
                                    "error_code": "ERR_AMT",
                                }
                            ],
                        },
                        "supervision_contract": {"max_reject_ratio": 0.15},
                    }
                )
            )

    app = create_app(database_url=f"sqlite+aiosqlite:///{ctrl_db}", llm=_WmLLM())
    async with app.router.lifespan_context(app):
        pid = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            tok_maker = await _login(client, "maker_alice")
            tok_bob = await _login(client, "data_checker_bob")
            tok_carol = await _login(client, "sec_checker_carol")
            tok_dave = await _login(client, "operator_dave")

            dev_proj = await client.post(
                "/api/v1/projects",
                headers={"Authorization": f"Bearer {tok_maker}"},
                json={"code": "wm-dev", "name": "水位线验证", "environment": "dev"},
            )
            dev_pid = dev_proj.json()["id"]
            users = (
                await client.get("/api/v1/auth/users", headers={"Authorization": f"Bearer {tok_maker}"})
            ).json()
            dave_id = next(u["id"] for u in users if u["username"] == "operator_dave")
            await client.post(
                f"/api/v1/projects/{dev_pid}/members",
                headers={"Authorization": f"Bearer {tok_maker}"},
                json={"user_id": dave_id, "role": "operator"},
            )

            h_m = {"Authorization": f"Bearer {tok_maker}"}
            h_d = {"Authorization": f"Bearer {tok_dave}"}
            src_id = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/connections",
                    headers=h_m,
                    json={"name": "s_wm", "source_type": "sqlite", "config": {"path": str(src_db), "user": "r"}},
                )
            ).json()["id"]
            tgt_id = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/connections",
                    headers=h_m,
                    json={"name": "t_wm", "source_type": "sqlite", "config": {"path": str(tgt_db), "user": "w"}},
                )
            ).json()["id"]
            p_src = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/connections/{src_id}/profile",
                    headers=h_m,
                    json={"asset_name": "orders"},
                )
            ).json()["id"]
            p_tgt = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/connections/{tgt_id}/profile",
                    headers=h_m,
                    json={"asset_name": "dws_orders"},
                )
            ).json()["id"]
            ds = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/studio/sessions",
                    headers=h_m,
                    json={
                        "pipeline_name": "wm-incremental-sync",
                        "user_prompt": "增量同步 orders",
                        "source_connection_id": src_id,
                        "target_connection_id": tgt_id,
                        "source_profile_ids": [p_src],
                        "target_profile_id": p_tgt,
                    },
                )
            ).json()
            ver_id = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/studio/sessions/{ds['id']}/freeze",
                    headers=h_m,
                    json={},
                )
            ).json()["id"]

            # 1. 首次运行：8 行读入 1 行拦截（0.125 >= 0.15*0.8=0.12 -> 触发监督预警但放行）
            prep1 = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/harness/preparations",
                    headers=h_m,
                    json={"pipeline_version_id": ver_id},
                )
            ).json()
            await client.post(
                f"/api/v1/projects/{dev_pid}/harness/preparations/{prep1['id']}/commit",
                headers=h_d,
                json={},
            )
            disp1 = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/execution/outbox/dispatch",
                    headers=h_d,
                    json={"mode": "inline"},
                )
            ).json()
            run1 = disp1["runs"][0]
            assert run1["status"] == "succeeded"
            assert run1["metrics_json"]["supervision_action"] == "warn"
            assert len(run1["metrics_json"]["supervision_warnings"]) == 1
            assert len(run1["metrics_json"]["throughput_series"]) >= 2
            assert len(run1["metrics_json"]["execution_logs"]) >= 3
            assert run1["metrics_json"]["next_watermark"] == "2026-12-01 10:07:00"

            # 2. 增量追加新数据 + 更新旧行 order_id=1，二次运行应保留 2..7 存量并更新 1、插入 9
            with sqlite3.connect(src_db) as conn:
                conn.execute("UPDATE orders SET amount = 999.0, updated_at = '2026-12-01 11:00:00' WHERE order_id = 1")
                conn.execute("INSERT INTO orders VALUES (9, 888.0, '2026-12-01 11:05:00')")
                conn.commit()

            prep2 = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/harness/preparations",
                    headers=h_m,
                    json={"pipeline_version_id": ver_id},
                )
            ).json()
            await client.post(
                f"/api/v1/projects/{dev_pid}/harness/preparations/{prep2['id']}/commit",
                headers=h_d,
                json={},
            )
            disp2 = (
                await client.post(
                    f"/api/v1/projects/{dev_pid}/execution/outbox/dispatch",
                    headers=h_d,
                    json={"mode": "inline"},
                )
            ).json()
            run2 = disp2["runs"][0]
            assert run2["status"] == "succeeded"
            assert run2["metrics_json"]["previous_watermark"] == "2026-12-01 10:07:00"
            assert run2["metrics_json"]["next_watermark"] == "2026-12-01 11:05:00"

            with sqlite3.connect(tgt_db) as conn:
                rows = dict(conn.execute("SELECT order_id, amount FROM dws_orders").fetchall())
            assert set(rows.keys()) == {1, 2, 3, 4, 5, 6, 7, 9}
            assert rows[1] == 999.0
            assert rows[9] == 888.0
            assert pid > 0 and tok_bob and tok_carol

    # 额外验证 RuntimeSupervisor.evaluate 直接返回 warn
    sup_warn = RuntimeSupervisor.evaluate(
        EtlPlan.model_validate(
            {
                "name": "w",
                "source_connection_id": 1,
                "target_connection_id": 2,
                "source_tables": ["t"],
                "target_table": "t",
                "shadow_table": "t__shadow",
                "field_mappings": [{"source_table": "t", "source_column": "id", "target_column": "id"}],
                "quality_contract": {"error_table": "t__error", "max_reject_ratio": 0.2, "rules": []},
                "supervision_contract": {"max_read_rows": 100, "max_reject_ratio": 0.2},
            }
        ),
        read_rows=85,
        valid_rows=85,
        rejected_rows=0,
        written_bytes=100,
        duration_seconds=0.1,
    )
    assert sup_warn.passed is True
    assert sup_warn.action == "warn"


async def test_clickhouse_s3_connectors_and_csv_source_execution(tmp_path: Path) -> None:
    # 1. ClickHouse HTTP 探查器
    def _ch_handler(request: httpx.Request) -> httpx.Response:
        sql = request.content.decode("utf-8")
        if "SELECT 1" in sql:
            return httpx.Response(200, json={"data": [{"ok": 1}]})
        if "system.tables" in sql:
            return httpx.Response(200, json={"data": [{"name": "events"}]})
        if "system.columns" in sql:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"name": "event_id", "type": "UInt64", "is_in_primary_key": 1},
                        {"name": "phone", "type": "String", "is_in_primary_key": 0},
                    ]
                },
            )
        if "count()" in sql:
            return httpx.Response(200, json={"data": [{"cnt": 1}]})
        return httpx.Response(
            200, json={"data": [{"event_id": 1, "phone": "13812345678"}]}
        )

    ch = ClickHouseIntrospector(
        {"host": "ch.local", "port": 8123, "database": "analytics", "user": "default"},
        "pw",
        transport=httpx.MockTransport(_ch_handler),
    )
    ok, _ = await ch.test_connection()
    assert ok is True
    assert await ch.list_assets() == ["events"]
    ch_prof = await ch.profile_asset("events")
    assert ch_prof.approx_row_count == 1
    assert ch_prof.masked_samples[0]["phone"] == "138****5678"

    # 2. S3 / MinIO 本地目录映射 & HTTP 模式
    bucket_dir = tmp_path / "minio_bucket"
    bucket_dir.mkdir()
    (bucket_dir / "users.csv").write_text(
        "user_id,phone\n1,13911112222\n", encoding="utf-8"
    )
    s3_local = S3MinioIntrospector({"local_root": str(bucket_dir)}, None)
    assert (await s3_local.test_connection())[0] is True
    assert await s3_local.list_assets() == ["users.csv"]
    s3_prof = await s3_local.profile_asset("users.csv")
    assert s3_prof.masked_samples[0]["phone"] == "139****2222"

    def _s3_handler(request: httpx.Request) -> httpx.Response:
        if "list-type=2" in str(request.url):
            xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                "<ListBucketResult><Contents><Key>orders.csv</Key></Contents></ListBucketResult>"
            )
            return httpx.Response(200, text=xml)
        return httpx.Response(200, content=b"order_id,amount\n10,99.5\n")

    s3_http = S3MinioIntrospector(
        {"endpoint_url": "http://minio.local:9000", "bucket": "dw"},
        "minio_secret",
        transport=httpx.MockTransport(_s3_handler),
    )
    assert await s3_http.list_assets() == ["orders.csv"]
    assert (await s3_http.fetch_rows("orders.csv")) == [{"order_id": 10, "amount": 99.5}]

    # 3. CSV 作为源端直接进入 DataPlaneRunner 同步至 SQLite 目标表
    csv_file = tmp_path / "src.csv"
    csv_file.write_text("order_id,phone,amount\n1,13812345678,50\n2,13987654321,80\n", encoding="utf-8")
    tgt_db = tmp_path / "csv_tgt.db"
    with sqlite3.connect(tgt_db) as conn:
        conn.execute("CREATE TABLE tgt_orders (order_id INTEGER PRIMARY KEY, phone TEXT, amount REAL)")
        conn.commit()

    src_conn = DataConnection(
        id=10,
        project_id=1,
        name="csv_src",
        source_type=SourceType.CSV.value,
        config_json={"path": str(csv_file)},
        secret_ref=None,
        created_by=1,
    )
    tgt_conn = DataConnection(
        id=11,
        project_id=1,
        name="sqlite_tgt",
        source_type=SourceType.SQLITE.value,
        config_json={"path": str(tgt_db)},
        secret_ref=None,
        created_by=1,
    )
    plan = EtlPlan.model_validate(
        {
            "name": "csv-to-sqlite",
            "source_connection_id": 10,
            "target_connection_id": 11,
            "source_tables": ["src.csv"],
            "target_table": "tgt_orders",
            "shadow_table": "tgt_orders__shadow",
            "sync_mode": "full",
            "write_mode": "shadow_swap",
            "primary_keys": ["order_id"],
            "field_mappings": [
                {"source_table": "src.csv", "source_column": "order_id", "target_column": "order_id", "target_type": "INTEGER"},
                {"source_table": "src.csv", "source_column": "phone", "target_column": "phone", "target_type": "TEXT", "sensitivity_level": "L3_CONFIDENTIAL", "masking_rule": "phone_mask"},
                {"source_table": "src.csv", "source_column": "amount", "target_column": "amount", "target_type": "REAL"},
            ],
            "quality_contract": {"error_table": "tgt_orders__error", "max_reject_ratio": 0.2, "rules": []},
        }
    )
    runner = DataPlaneRunner(FernetDBSecretProvider("2wS9J4b8vP3nL6kM1qR5tY8uZ0xC7eA4fG2hJ9kL3mN="))
    outcome = await runner.execute_run(
        plan,
        'env { job.mode = "BATCH" }\nsource { LocalFile { path = "src.csv" } }\nsink { Jdbc { table = "tgt_orders__shadow" } }\n',
        src_conn,
        tgt_conn,
        run_id=88,
    )
    assert outcome.status == ExecutionStatus.SUCCEEDED
    with sqlite3.connect(tgt_db) as conn:
        rows = conn.execute("SELECT order_id, phone FROM tgt_orders ORDER BY order_id").fetchall()
    assert rows == [(1, "138****5678"), (2, "139****4321")]


async def test_secret_rotation_member_management_and_cancel_run(tmp_path: Path) -> None:
    ctrl_db = tmp_path / "ctrl_ops.db"
    src_db = tmp_path / "src_ops.db"
    tgt_db = tmp_path / "tgt_ops.db"
    with sqlite3.connect(src_db) as c:
        c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        c.commit()
    with sqlite3.connect(tgt_db) as c:
        c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        c.commit()

    class _SimpleLLM:
        async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
            if "解析用户的自然语言 ETL 需求" in str(messages[0].content):
                return SimpleNamespace(
                    content=json.dumps(
                        {
                            "sync_mode": "full",
                            "write_mode": "shadow_swap",
                            "primary_keys": ["id"],
                            "dedup_strategy": "unique_key_upsert",
                            "pii_policy": "mask",
                            "missing_params": [],
                        }
                    )
                )
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "name": "cancel-test",
                        "source_tables": ["t"],
                        "target_table": "t",
                        "shadow_table": "t__shadow",
                        "sync_mode": "full",
                        "write_mode": "shadow_swap",
                        "primary_keys": ["id"],
                        "dedup_strategy": "unique_key_upsert",
                        "join_sql": "SELECT id FROM t",
                        "field_mappings": [
                            {"source_table": "t", "source_column": "id", "target_column": "id", "source_type": "INTEGER", "target_type": "INTEGER"}
                        ],
                        "quality_contract": {"error_table": "t__error", "max_reject_ratio": 0.2, "rules": []},
                    }
                )
            )

    app = create_app(database_url=f"sqlite+aiosqlite:///{ctrl_db}", llm=_SimpleLLM())
    async with app.router.lifespan_context(app):
        pid = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            tok_maker = await _login(client, "maker_alice")
            tok_op = await _login(client, "operator_dave")
            h_m = {"Authorization": f"Bearer {tok_maker}"}
            h_op = {"Authorization": f"Bearer {tok_op}"}

            # 1. 可分配用户列表 & 成员增删
            users = (await client.get("/api/v1/auth/users", headers=h_m)).json()
            assert len(users) >= 5
            assert all("password_hash" not in u for u in users)

            proj = (
                await client.post(
                    "/api/v1/projects",
                    headers=h_m,
                    json={"code": "ops-proj", "name": "成员运维测试", "environment": "dev"},
                )
            ).json()
            new_pid = proj["id"]
            op_uid = next(u["id"] for u in users if u["username"] == "operator_dave")
            assigned = await client.post(
                f"/api/v1/projects/{new_pid}/members",
                headers=h_m,
                json={"user_id": op_uid, "role": "operator"},
            )
            assert assigned.status_code == 201
            member_id = assigned.json()["id"]

            bob_uid = next(u["id"] for u in users if u["username"] == "data_checker_bob")
            bob_mem = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/members",
                    headers=h_m,
                    json={"user_id": bob_uid, "role": "data_checker"},
                )
            ).json()
            del_resp = await client.delete(
                f"/api/v1/projects/{new_pid}/members/{bob_mem['id']}", headers=h_m
            )
            assert del_resp.status_code == 204
            assert member_id > 0

            # 2. 凭据轮转权限控制与 Ledger 存证
            conn_resp = await client.post(
                f"/api/v1/projects/{new_pid}/connections",
                headers=h_m,
                json={"name": "s_ops", "source_type": "sqlite", "config": {"path": str(src_db)}, "secret": "old_pw"},
            )
            cid = conn_resp.json()["id"]

            forbid_rot = await client.post(
                f"/api/v1/projects/{new_pid}/connections/{cid}/rotate-secret",
                headers=h_m,
                json={"new_secret": "new_pw_123"},
            )
            assert forbid_rot.status_code == 403

            rot_ok = await client.post(
                f"/api/v1/projects/{new_pid}/connections/{cid}/rotate-secret",
                headers=h_op,
                json={"new_secret": "new_pw_456", "reason": "定期密钥轮转"},
            )
            assert rot_ok.status_code == 200
            assert rot_ok.json()["rotated"] is True
            assert "new_pw_456" not in rot_ok.text

            # 3. 任务中止 cancel_run
            tgt_cid = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/connections",
                    headers=h_m,
                    json={"name": "t_ops", "source_type": "sqlite", "config": {"path": str(tgt_db)}},
                )
            ).json()["id"]
            p_src = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/connections/{cid}/profile",
                    headers=h_m,
                    json={"asset_name": "t"},
                )
            ).json()["id"]
            p_tgt = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/connections/{tgt_cid}/profile",
                    headers=h_m,
                    json={"asset_name": "t"},
                )
            ).json()["id"]
            ds = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/studio/sessions",
                    headers=h_m,
                    json={
                        "pipeline_name": "cancel-test",
                        "user_prompt": "同步 t",
                        "source_connection_id": cid,
                        "target_connection_id": tgt_cid,
                        "source_profile_ids": [p_src],
                        "target_profile_id": p_tgt,
                    },
                )
            ).json()
            ver = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/studio/sessions/{ds['id']}/freeze",
                    headers=h_m,
                    json={},
                )
            ).json()
            prep = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/harness/preparations",
                    headers=h_m,
                    json={"pipeline_version_id": ver["id"]},
                )
            ).json()
            commit_res = (
                await client.post(
                    f"/api/v1/projects/{new_pid}/harness/preparations/{prep['id']}/commit",
                    headers=h_op,
                    json={},
                )
            ).json()
            run_id = commit_res["execution_run"]["id"]

            cancel_resp = await client.post(
                f"/api/v1/projects/{new_pid}/execution/runs/{run_id}/cancel",
                headers=h_op,
                json={"reason": "取消排队任务"},
            )
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["status"] == "aborted"

            verify = await client.get(
                f"/api/v1/projects/{new_pid}/harness/ledger/verify",
                headers=h_op,
            )
            assert verify.json()["valid"] is True
            assert pid > 0
