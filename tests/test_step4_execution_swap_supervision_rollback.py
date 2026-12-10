"""Step 4 自动化测试：质量契约分流、影子表原子 Swap、30% 脏数据超限硬中断、根因诊断、受管回滚与 Celery 注册。"""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

import app.execution.tasks  # noqa: F401
from app.execution.celery_app import celery_app
from app.execution.seatunnel_client import SeaTunnelClient
from main import create_app
from scripts.seed_demo import DEMO_PASSWORD, seed_demo_data


async def _login(client: httpx.AsyncClient, username: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": DEMO_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _setup_scenario1_dbs(src_db: Path, tgt_db: Path) -> None:
    with sqlite3.connect(src_db) as conn:
        conn.execute(
            """
            CREATE TABLE users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                phone TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE orders (
                order_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                order_amount REAL NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute("INSERT INTO users VALUES (1, 'zhangwei', '13812345678')")
        conn.execute("INSERT INTO users VALUES (2, 'lina', '13987654321')")
        conn.execute(
            """
            INSERT INTO orders VALUES
            (101, 1, 299.0, '2026-12-01 10:00:00'),
            (102, 2, 180.0, '2026-12-01 10:05:00'),
            (103, 1, 99.5,  '2026-12-01 10:10:00'),
            (104, 2, 420.0, '2026-12-01 10:15:00'),
            (105, 1, 510.0, '2026-12-01 10:20:00'),
            (106, 2, -50.0, '2026-12-01 10:25:00')
            """
        )
        conn.commit()

    with sqlite3.connect(tgt_db) as conn:
        conn.execute(
            """
            CREATE TABLE dws_order_user_wide (
                order_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                username TEXT,
                phone TEXT,
                order_amount REAL,
                updated_at TEXT
            )
            """
        )
        # 插入 1 条历史旧数据验证原子 Swap 与 Swap 后回滚可恢复原状
        conn.execute(
            "INSERT INTO dws_order_user_wide VALUES (999, 9, 'legacy_user', '130****0000', 10.0, '2026-11-01 00:00:00')"
        )
        conn.commit()


def _setup_scenario2_dbs(src_db: Path, tgt_db: Path) -> None:
    with sqlite3.connect(src_db) as conn:
        conn.execute(
            """
            CREATE TABLE raw_access_logs (
                log_id INTEGER PRIMARY KEY,
                user_id_raw TEXT,
                event_time_raw TEXT,
                latency_ms INTEGER,
                request_path TEXT
            )
            """
        )
        conn.execute(
            """
            INSERT INTO raw_access_logs VALUES
            (1,  '1001',   '2026-12-01 09:00:01', 23,  '/api/orders'),
            (2,  '1002',   '2026-12-01 09:00:02', 41,  '/api/users'),
            (3,  'BAD_ID', 'invalid-date',       -15,  '/api/pay'),
            (4,  '1003',   '2026-12-01 09:00:04', 18,  '/api/items'),
            (5,  '1004',   '2026-12-01 09:00:05', 35,  '/api/cart'),
            (6,  NULL,     '2026-99-99 99:99:99', -99, '/api/pay'),
            (7,  '1005',   '2026-12-01 09:00:07', 29,  '/api/orders'),
            (8,  '1001',   '2026-12-01 09:00:08', 52,  '/api/search'),
            (9,  'NaN',    'not-a-timestamp',     -1,  '/api/refund'),
            (10, '1002',   '2026-12-01 09:00:10', 19,  '/api/home')
            """
        )
        conn.commit()

    with sqlite3.connect(tgt_db) as conn:
        conn.execute(
            """
            CREATE TABLE dwd_access_logs (
                log_id INTEGER PRIMARY KEY,
                user_id INTEGER,
                event_time TEXT,
                latency_ms INTEGER,
                request_path TEXT
            )
            """
        )
        conn.commit()


class _Step4FakeLLM:
    def __init__(self, scenario: int) -> None:
        self._scenario = scenario

    async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
        sys_text = str(messages[0].content)
        if "解析用户的自然语言 ETL 需求" in sys_text:
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "sync_mode": "incremental",
                        "write_mode": "shadow_swap",
                        "primary_keys": ["order_id" if self._scenario == 1 else "log_id"],
                        "dedup_strategy": "unique_key_upsert",
                        "watermark_column": "updated_at" if self._scenario == 1 else "event_time_raw",
                        "pii_policy": "mask",
                        "missing_params": [],
                    }
                )
            )

        if self._scenario == 1:
            plan = {
                "name": "s1-order-wide-sync",
                "source_tables": ["orders", "users"],
                "target_table": "dws_order_user_wide",
                "shadow_table": "dws_order_user_wide__shadow",
                "sync_mode": "incremental",
                "write_mode": "shadow_swap",
                "primary_keys": ["order_id"],
                "dedup_strategy": "unique_key_upsert",
                "watermark_column": "updated_at",
                "join_sql": (
                    "SELECT o.order_id, o.user_id, u.username, u.phone, "
                    "o.order_amount, o.updated_at "
                    "FROM orders o INNER JOIN users u ON o.user_id = u.user_id "
                    "WHERE o.updated_at > :watermark"
                ),
                "field_mappings": [
                    {"source_table": "orders", "source_column": "order_id", "target_column": "order_id", "source_type": "INTEGER", "target_type": "INTEGER"},
                    {"source_table": "orders", "source_column": "user_id", "target_column": "user_id", "source_type": "INTEGER", "target_type": "INTEGER"},
                    {"source_table": "users", "source_column": "username", "target_column": "username", "source_type": "TEXT", "target_type": "TEXT"},
                    {"source_table": "users", "source_column": "phone", "target_column": "phone", "source_type": "TEXT", "target_type": "TEXT", "masking_rule": "phone_mask"},
                    {"source_table": "orders", "source_column": "order_amount", "target_column": "order_amount", "source_type": "REAL", "target_type": "REAL"},
                    {"source_table": "orders", "source_column": "updated_at", "target_column": "updated_at", "source_type": "TEXT", "target_type": "TEXT"},
                ],
                "quality_contract": {
                    "error_table": "dws_order_user_wide__error",
                    "max_reject_ratio": 0.20,
                    "rules": [
                        {
                            "rule_id": "positive_amount",
                            "column": "order_amount",
                            "rule_type": "range",
                            "expression": "order_amount > 0",
                            "error_code": "ERR_INVALID_AMOUNT",
                        }
                    ],
                },
            }
        else:
            plan = {
                "name": "s2-access-logs-clean",
                "source_tables": ["raw_access_logs"],
                "target_table": "dwd_access_logs",
                "shadow_table": "dwd_access_logs__shadow",
                "sync_mode": "incremental",
                "write_mode": "shadow_swap",
                "primary_keys": ["log_id"],
                "dedup_strategy": "unique_key_upsert",
                "watermark_column": "event_time_raw",
                "join_sql": (
                    "SELECT log_id, user_id_raw AS user_id, event_time_raw AS event_time, "
                    "latency_ms, request_path FROM raw_access_logs"
                ),
                "field_mappings": [
                    {"source_table": "raw_access_logs", "source_column": "log_id", "target_column": "log_id", "source_type": "INTEGER", "target_type": "INTEGER"},
                    {"source_table": "raw_access_logs", "source_column": "user_id_raw", "target_column": "user_id", "source_type": "TEXT", "target_type": "INTEGER"},
                    {"source_table": "raw_access_logs", "source_column": "event_time_raw", "target_column": "event_time", "source_type": "TEXT", "target_type": "DATETIME"},
                    {"source_table": "raw_access_logs", "source_column": "latency_ms", "target_column": "latency_ms", "source_type": "INTEGER", "target_type": "INTEGER"},
                    {"source_table": "raw_access_logs", "source_column": "request_path", "target_column": "request_path", "source_type": "TEXT", "target_type": "TEXT"},
                ],
                "quality_contract": {
                    "error_table": "dwd_access_logs__error",
                    "max_reject_ratio": 0.20,
                    "rules": [
                        {
                            "rule_id": "valid_user_id",
                            "column": "user_id",
                            "rule_type": "type_cast",
                            "expression": "CAST(user_id AS INT)",
                            "error_code": "ERR_BAD_USER_ID",
                        },
                        {
                            "rule_id": "valid_event_time",
                            "column": "event_time",
                            "rule_type": "datetime",
                            "expression": "DATETIME(event_time)",
                            "error_code": "ERR_BAD_TIMESTAMP",
                        },
                        {
                            "rule_id": "non_negative_latency",
                            "column": "latency_ms",
                            "rule_type": "range",
                            "expression": "latency_ms >= 0",
                            "error_code": "ERR_NEGATIVE_LATENCY",
                        },
                    ],
                },
            }
        return SimpleNamespace(content=json.dumps(plan, ensure_ascii=False))


async def _prepare_and_commit_run(
    client: httpx.AsyncClient,
    project_id: int,
    tokens: dict[str, str],
    src_db: Path,
    tgt_db: Path,
    *,
    src_tables: list[str],
    tgt_table: str,
    pipeline_name: str,
) -> dict[str, Any]:
    maker_h = {"Authorization": f"Bearer {tokens['maker_alice']}"}
    src_id = (
        await client.post(
            f"/api/v1/projects/{project_id}/connections",
            headers=maker_h,
            json={"name": f"src_{pipeline_name}", "source_type": "sqlite", "config": {"path": str(src_db), "user": "r"}, "secret": "s1"},
        )
    ).json()["id"]
    tgt_id = (
        await client.post(
            f"/api/v1/projects/{project_id}/connections",
            headers=maker_h,
            json={"name": f"tgt_{pipeline_name}", "source_type": "sqlite", "config": {"path": str(tgt_db), "user": "w"}, "secret": "s2"},
        )
    ).json()["id"]

    src_pids: list[int] = []
    for tbl in src_tables:
        p = await client.post(
            f"/api/v1/projects/{project_id}/connections/{src_id}/profile",
            headers=maker_h,
            json={"asset_name": tbl, "sample_limit": 10},
        )
        assert p.status_code == 201, p.text
        src_pids.append(p.json()["id"])

    tgt_pid = (
        await client.post(
            f"/api/v1/projects/{project_id}/connections/{tgt_id}/profile",
            headers=maker_h,
            json={"asset_name": tgt_table, "sample_limit": 10},
        )
    ).json()["id"]

    ds_resp = await client.post(
        f"/api/v1/projects/{project_id}/studio/sessions",
        headers=maker_h,
        json={
            "pipeline_name": pipeline_name,
            "user_prompt": f"同步 {src_tables} 至 {tgt_table}",
            "source_connection_id": src_id,
            "target_connection_id": tgt_id,
            "source_profile_ids": src_pids,
            "target_profile_id": tgt_pid,
        },
    )
    assert ds_resp.status_code == 201, ds_resp.text
    ds_id = ds_resp.json()["id"]

    fr_resp = await client.post(
        f"/api/v1/projects/{project_id}/studio/sessions/{ds_id}/freeze",
        headers=maker_h,
        json={},
    )
    assert fr_resp.status_code == 201, fr_resp.text
    ver_id = fr_resp.json()["id"]

    prep_resp = await client.post(
        f"/api/v1/projects/{project_id}/harness/preparations",
        headers=maker_h,
        json={"pipeline_version_id": ver_id},
    )
    assert prep_resp.status_code == 201, prep_resp.text
    prep_id = prep_resp.json()["id"]

    await client.post(
        f"/api/v1/projects/{project_id}/harness/preparations/{prep_id}/approve",
        headers={"Authorization": f"Bearer {tokens['data_checker_bob']}"},
        json={"slot_role": "data_checker", "decision": "approved"},
    )
    await client.post(
        f"/api/v1/projects/{project_id}/harness/preparations/{prep_id}/approve",
        headers={"Authorization": f"Bearer {tokens['sec_checker_carol']}"},
        json={"slot_role": "security_checker", "decision": "approved"},
    )

    c_resp = await client.post(
        f"/api/v1/projects/{project_id}/harness/preparations/{prep_id}/commit",
        headers={"Authorization": f"Bearer {tokens['operator_dave']}"},
        json={"note": "step4 dispatch"},
    )
    assert c_resp.status_code == 201, c_resp.text
    return c_resp.json()


async def test_execution_quality_routing_shadow_swap_and_post_swap_rollback(
    tmp_path: Path,
) -> None:
    ctrl_db = tmp_path / "ctrl_exec_1.db"
    src_db = tmp_path / "src_exec_1.db"
    tgt_db = tmp_path / "tgt_exec_1.db"
    _setup_scenario1_dbs(src_db, tgt_db)

    app = create_app(
        database_url=f"sqlite+aiosqlite:///{ctrl_db}",
        llm=_Step4FakeLLM(scenario=1),
    )

    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            tokens = {
                u: await _login(client, u)
                for u in ("maker_alice", "data_checker_bob", "sec_checker_carol", "operator_dave", "auditor_eve")
            }
            committed = await _prepare_and_commit_run(
                client,
                project_id,
                tokens,
                src_db,
                tgt_db,
                src_tables=["orders", "users"],
                tgt_table="dws_order_user_wide",
                pipeline_name="s1-order-wide-sync",
            )
            run_id = committed["execution_run"]["id"]

            # Dispatch outbox inline -> 有效 5 行写影子表并原子 Swap，1 行负金额分流进错误表
            disp = await client.post(
                f"/api/v1/projects/{project_id}/execution/outbox/dispatch",
                headers={"Authorization": f"Bearer {tokens['operator_dave']}"},
                json={"mode": "inline"},
            )
            assert disp.status_code == 200, disp.text
            assert disp.json()["dispatched_count"] == 1

            report_resp = await client.get(
                f"/api/v1/projects/{project_id}/execution/runs/{run_id}/report",
                headers={"Authorization": f"Bearer {tokens['auditor_eve']}"},
            )
            assert report_resp.status_code == 200
            report = report_resp.json()
            assert report["execution_run"]["status"] == "succeeded"
            assert report["metrics"]["atomic_swap_completed"] is True
            assert report["quality_report"]["valid_rows"] == 5
            assert report["quality_report"]["rejected_rows"] == 1
            assert report["quality_report"]["error_code_counts"] == {"ERR_INVALID_AMOUNT": 1}

            # 验证目标正式表（已被原子 Swap 替换）仅含 5 条有效且脱敏后的行
            with sqlite3.connect(tgt_db) as t_conn:
                wide_rows = t_conn.execute(
                    "SELECT order_id, phone FROM dws_order_user_wide ORDER BY order_id"
                ).fetchall()
                err_rows = t_conn.execute(
                    "SELECT error_code, raw_record FROM dws_order_user_wide__error"
                ).fetchall()
            assert len(wide_rows) == 5
            assert all(r[0] != 999 for r in wide_rows)
            assert wide_rows[0][1] == "138****5678"
            assert len(err_rows) == 1
            assert err_rows[0][0] == "ERR_INVALID_AMOUNT"

            # 验证 Swap 后受管回滚可恢复正式表历史版本 (999)
            rb_resp = await client.post(
                f"/api/v1/projects/{project_id}/execution/runs/{run_id}/rollback",
                headers={"Authorization": f"Bearer {tokens['operator_dave']}"},
                json={"reason": "灰度回滚旧表"},
            )
            assert rb_resp.status_code == 200, rb_resp.text
            assert rb_resp.json()["execution_run"]["status"] == "rolled_back"
            with sqlite3.connect(tgt_db) as t_conn:
                restored_ids = [
                    r[0] for r in t_conn.execute("SELECT order_id FROM dws_order_user_wide").fetchall()
                ]
            assert restored_ids == [999]

            verify = await client.get(
                f"/api/v1/projects/{project_id}/harness/ledger/verify",
                headers={"Authorization": f"Bearer {tokens['auditor_eve']}"},
            )
            assert verify.json()["valid"] is True


async def test_supervision_hard_abort_diagnosis_and_pre_swap_rollback(
    tmp_path: Path,
) -> None:
    ctrl_db = tmp_path / "ctrl_exec_2.db"
    src_db = tmp_path / "src_exec_2.db"
    tgt_db = tmp_path / "tgt_exec_2.db"
    _setup_scenario2_dbs(src_db, tgt_db)

    app = create_app(
        database_url=f"sqlite+aiosqlite:///{ctrl_db}",
        llm=_Step4FakeLLM(scenario=2),
    )

    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            tokens = {
                u: await _login(client, u)
                for u in ("maker_alice", "data_checker_bob", "sec_checker_carol", "operator_dave", "auditor_eve")
            }
            committed = await _prepare_and_commit_run(
                client,
                project_id,
                tokens,
                src_db,
                tgt_db,
                src_tables=["raw_access_logs"],
                tgt_table="dwd_access_logs",
                pipeline_name="s2-access-logs-clean",
            )
            run_id = committed["execution_run"]["id"]

            disp = await client.post(
                f"/api/v1/projects/{project_id}/execution/outbox/dispatch",
                headers={"Authorization": f"Bearer {tokens['operator_dave']}"},
                json={"mode": "inline"},
            )
            assert disp.status_code == 200, disp.text

            report = (
                await client.get(
                    f"/api/v1/projects/{project_id}/execution/runs/{run_id}/report",
                    headers={"Authorization": f"Bearer {tokens['auditor_eve']}"},
                )
            ).json()
            assert report["execution_run"]["status"] == "aborted"
            assert report["metrics"]["atomic_swap_completed"] is False
            assert report["quality_report"]["total_read_rows"] == 10
            assert report["quality_report"]["rejected_rows"] == 3
            assert report["quality_report"]["reject_ratio"] == 0.3
            assert report["diagnosis"]["root_cause_category"] == "DATA_QUALITY_BREACH"
            assert "SUPERVISION_MAX_REJECT_RATIO" in report["diagnosis"]["violated_rules"]
            assert len(report["diagnosis"]["remediation_steps"]) >= 2

            # 正式表保持 0 行未污染，错误表 3 行，影子表存在 7 行待回滚清理
            with sqlite3.connect(tgt_db) as t_conn:
                formal_cnt = t_conn.execute("SELECT COUNT(*) FROM dwd_access_logs").fetchone()[0]
                err_cnt = t_conn.execute("SELECT COUNT(*) FROM dwd_access_logs__error").fetchone()[0]
                shadow_cnt = t_conn.execute("SELECT COUNT(*) FROM dwd_access_logs__shadow").fetchone()[0]
            assert formal_cnt == 0
            assert err_cnt == 3
            assert shadow_cnt == 7

            # 操作员触发受管回滚 -> 清理未发布的脏影子表，保留错误表审计明细
            rb = await client.post(
                f"/api/v1/projects/{project_id}/execution/runs/{run_id}/rollback",
                headers={"Authorization": f"Bearer {tokens['operator_dave']}"},
                json={"reason": "30%脏数据超限回滚清理影子表"},
            )
            assert rb.status_code == 200, rb.text
            assert rb.json()["execution_run"]["status"] == "rolled_back"
            assert rb.json()["rollback_summary"]["action"] == "cleanup_unpublished_shadow_table"

            with sqlite3.connect(tgt_db) as t_conn:
                shadow_exists = t_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='dwd_access_logs__shadow'"
                ).fetchone()
                err_cnt_after = t_conn.execute("SELECT COUNT(*) FROM dwd_access_logs__error").fetchone()[0]
            assert shadow_exists is None
            assert err_cnt_after == 3

            verify = await client.get(
                f"/api/v1/projects/{project_id}/harness/ledger/verify",
                headers={"Authorization": f"Bearer {tokens['auditor_eve']}"},
            )
            assert verify.json()["valid"] is True


def test_celery_registration_and_hocon_secret_materialization() -> None:
    assert "app.execution.tasks.execute_run_task" in celery_app.tasks
    assert "app.execution.tasks.poll_outbox_task" in celery_app.tasks
    assert "poll-harness-outbox-every-10s" in celery_app.conf.beat_schedule

    hocon = """
    env { job.mode = "BATCH" }
    source { Jdbc { user = "root", password = "${SECRET_REF:conn_1}" } }
    sink { Doris { username = "root", password = "${SECRET_REF:conn_2}" } }
    """
    materialized = SeaTunnelClient.hocon_to_seatunnel_json(
        hocon, {"conn_1": "mysql_real_pw", "conn_2": "doris_real_pw"}
    )
    assert materialized["source"]["Jdbc"]["password"] == "mysql_real_pw"
    assert materialized["sink"]["Doris"]["password"] == "doris_real_pw"
    assert "mysql_real_pw" not in hocon
