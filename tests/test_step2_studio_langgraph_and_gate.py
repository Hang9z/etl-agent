"""Step 2 自动化测试：LangGraph 中断/恢复、确定性门禁、有限自动修复、不可变版本冻结与 Diff。"""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from pyhocon import ConfigFactory

from main import create_app
from scripts.seed_demo import DEMO_PASSWORD, seed_demo_data


async def _login(client: httpx.AsyncClient, username: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": DEMO_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _setup_biz_sqlite(src_db: Path, tgt_db: Path) -> None:
    with sqlite3.connect(src_db) as conn:
        conn.execute(
            """
            CREATE TABLE users (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                phone TEXT NOT NULL,
                city TEXT NOT NULL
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
        conn.execute(
            "INSERT INTO users VALUES (1, 'alice', '13812345678', '北京')"
        )
        conn.execute(
            "INSERT INTO orders VALUES (101, 1, 299.5, '2026-12-01T10:00:00')"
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
                city TEXT,
                order_amount REAL,
                updated_at TEXT
            )
            """
        )
        conn.commit()


class _Scenario1FakeLLM:
    """模拟“首次缺失参数中断 -> 澄清恢复生成 -> 通过门禁”的大模型响应。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
        sys_text = str(messages[0].content)
        self.calls.append(sys_text[:30])
        if "解析用户的自然语言 ETL 需求" in sys_text:
            payload = {
                "sync_mode": "incremental",
                "write_mode": "shadow_swap",
                "primary_keys": [],
                "dedup_strategy": "none",
                "watermark_column": None,
                "pii_policy": "unspecified",
                "missing_params": ["primary_key_dedup", "watermark_column", "pii_policy"],
            }
            return SimpleNamespace(content=json.dumps(payload, ensure_ascii=False))

        plan_payload = {
            "name": "order-user-wide-sync",
            "description": "订单与用户宽表增量同步",
            "source_tables": ["orders", "users"],
            "target_table": "dws_order_user_wide",
            "shadow_table": "dws_order_user_wide__shadow",
            "sync_mode": "incremental",
            "write_mode": "shadow_swap",
            "primary_keys": ["order_id"],
            "dedup_strategy": "unique_key_upsert",
            "watermark_column": "updated_at",
            "join_sql": (
                "SELECT o.order_id, o.user_id, u.username, "
                "CONCAT(SUBSTR(u.phone, 1, 3), '****', SUBSTR(u.phone, 8)) AS phone, "
                "u.city, o.order_amount, o.updated_at "
                "FROM orders o INNER JOIN users u ON o.user_id = u.user_id"
            ),
            "field_mappings": [
                {
                    "source_table": "orders",
                    "source_column": "order_id",
                    "target_column": "order_id",
                    "source_type": "INTEGER",
                    "target_type": "INTEGER",
                },
                {
                    "source_table": "orders",
                    "source_column": "user_id",
                    "target_column": "user_id",
                    "source_type": "INTEGER",
                    "target_type": "INTEGER",
                },
                {
                    "source_table": "users",
                    "source_column": "username",
                    "target_column": "username",
                    "source_type": "TEXT",
                    "target_type": "TEXT",
                },
                {
                    "source_table": "users",
                    "source_column": "phone",
                    "target_column": "phone",
                    "source_type": "TEXT",
                    "target_type": "TEXT",
                    "masking_rule": "phone_mask",
                    "transform_expr": "CONCAT(SUBSTR(phone, 1, 3), '****', SUBSTR(phone, 8))",
                },
                {
                    "source_table": "orders",
                    "source_column": "order_amount",
                    "target_column": "order_amount",
                    "source_type": "REAL",
                    "target_type": "REAL",
                },
                {
                    "source_table": "orders",
                    "source_column": "updated_at",
                    "target_column": "updated_at",
                    "source_type": "TEXT",
                    "target_type": "TEXT",
                },
            ],
            "quality_contract": {
                "error_table": "dws_order_user_wide__error",
                "max_reject_ratio": 0.2,
                "rules": [
                    {
                        "rule_id": "r_amount_pos",
                        "column": "order_amount",
                        "rule_type": "range",
                        "expression": "order_amount > 0",
                        "error_code": "ERR_INVALID_AMOUNT",
                    }
                ],
            },
        }
        return SimpleNamespace(content=f"```json\n{json.dumps(plan_payload, ensure_ascii=False)}\n```")


class _RepairFakeLLM:
    """模拟首次生成漏掉 PII 脱敏规则，经过门禁自动修复后通过校验的响应。"""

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

        base_plan = {
            "name": "repairable-pipeline",
            "description": "测试门禁有限自修复",
            "source_tables": ["orders", "users"],
            "target_table": "dws_order_user_wide",
            "shadow_table": "dws_order_user_wide__shadow",
            "sync_mode": "incremental",
            "write_mode": "shadow_swap",
            "primary_keys": ["order_id"],
            "dedup_strategy": "unique_key_upsert",
            "watermark_column": "updated_at",
            "join_sql": (
                "SELECT o.order_id, u.phone, o.order_amount, o.updated_at "
                "FROM orders o JOIN users u ON o.user_id = u.user_id"
            ),
            "field_mappings": [
                {
                    "source_table": "orders",
                    "source_column": "order_id",
                    "target_column": "order_id",
                    "source_type": "INTEGER",
                    "target_type": "INTEGER",
                },
                {
                    "source_table": "users",
                    "source_column": "phone",
                    "target_column": "phone",
                    "source_type": "TEXT",
                    "target_type": "TEXT",
                },
                {
                    "source_table": "orders",
                    "source_column": "order_amount",
                    "target_column": "order_amount",
                    "source_type": "REAL",
                    "target_type": "REAL",
                },
                {
                    "source_table": "orders",
                    "source_column": "updated_at",
                    "target_column": "updated_at",
                    "source_type": "TEXT",
                    "target_type": "TEXT",
                },
            ],
            "quality_contract": {
                "error_table": "dws_order_user_wide__error",
                "max_reject_ratio": 0.2,
                "rules": [],
            },
        }
        if "自动修复器" in sys_text:
            base_plan["field_mappings"][1]["masking_rule"] = "phone_mask"
            base_plan["field_mappings"][1]["transform_expr"] = (
                "CONCAT(SUBSTR(phone, 1, 3), '****', SUBSTR(phone, 8))"
            )
        return SimpleNamespace(content=json.dumps(base_plan, ensure_ascii=False))


async def _prepare_connections_and_profiles(
    client: httpx.AsyncClient,
    project_id: int,
    maker_token: str,
    src_db: Path,
    tgt_db: Path,
) -> tuple[int, int, int, int, int]:
    headers = {"Authorization": f"Bearer {maker_token}"}
    src_resp = await client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers=headers,
        json={
            "name": "sqlite_oltp_src",
            "source_type": "sqlite",
            "config": {"path": str(src_db), "user": "oltp_reader"},
            "secret": "test_secret_123",
        },
    )
    assert src_resp.status_code == 201, src_resp.text
    src_id = src_resp.json()["id"]

    tgt_resp = await client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers=headers,
        json={
            "name": "sqlite_dw_tgt",
            "source_type": "sqlite",
            "config": {"path": str(tgt_db), "user": "dw_writer"},
            "secret": "tgt_secret_456",
        },
    )
    assert tgt_resp.status_code == 201, tgt_resp.text
    tgt_id = tgt_resp.json()["id"]

    p_orders = await client.post(
        f"/api/v1/projects/{project_id}/connections/{src_id}/profile",
        headers=headers,
        json={"asset_name": "orders", "sample_limit": 10},
    )
    assert p_orders.status_code == 201, p_orders.text

    p_users = await client.post(
        f"/api/v1/projects/{project_id}/connections/{src_id}/profile",
        headers=headers,
        json={"asset_name": "users", "sample_limit": 10},
    )
    assert p_users.status_code == 201, p_users.text

    p_tgt = await client.post(
        f"/api/v1/projects/{project_id}/connections/{tgt_id}/profile",
        headers=headers,
        json={"asset_name": "dws_order_user_wide", "sample_limit": 10},
    )
    assert p_tgt.status_code == 201, p_tgt.text

    return (
        src_id,
        tgt_id,
        p_orders.json()["id"],
        p_users.json()["id"],
        p_tgt.json()["id"],
    )


async def test_langgraph_interrupt_resume_gate_freeze_and_diff(tmp_path: Path) -> None:
    ctrl_db = tmp_path / "control_studio_1.db"
    src_db = tmp_path / "src_oltp_1.db"
    tgt_db = tmp_path / "tgt_dw_1.db"
    _setup_biz_sqlite(src_db, tgt_db)

    fake_llm = _Scenario1FakeLLM()
    app = create_app(database_url=f"sqlite+aiosqlite:///{ctrl_db}", llm=fake_llm)

    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            maker_token = await _login(client, "maker_alice")
            auditor_token = await _login(client, "auditor_eve")
            headers = {"Authorization": f"Bearer {maker_token}"}

            src_id, tgt_id, orders_pid, users_pid, tgt_pid = (
                await _prepare_connections_and_profiles(
                    client, project_id, maker_token, src_db, tgt_db
                )
            )

            # 1. 发起自然语言设计会话 -> 缺少主键去重/水位线/PII策略，触发 LangGraph 中断
            start_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions",
                headers=headers,
                json={
                    "pipeline_name": "order-user-wide-sync",
                    "user_prompt": "将 orders 订单表与 users 用户表汇总同步到 dws_order_user_wide 宽表",
                    "source_connection_id": src_id,
                    "target_connection_id": tgt_id,
                    "source_profile_ids": [orders_pid, users_pid],
                    "target_profile_id": tgt_pid,
                },
            )
            assert start_resp.status_code == 201, start_resp.text
            ds = start_resp.json()
            assert ds["status"] == "interrupted"
            assert ds["pending_interrupt"] is not None
            fields = {q["field"] for q in ds["pending_interrupt"]["questions"]}
            assert {"dedup_strategy", "watermark_column", "pii_policy"} <= fields

            # 2. 补充参数后从 Checkpoint 恢复 -> 生成 EtlPlan + HOCON 并通过静态门禁
            resume_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/resume",
                headers=headers,
                json={
                    "answers": {
                        "primary_keys": ["order_id"],
                        "dedup_strategy": "unique_key_upsert",
                        "watermark_column": "updated_at",
                        "pii_policy": "mask",
                    }
                },
            )
            assert resume_resp.status_code == 200, resume_resp.text
            resumed = resume_resp.json()
            assert resumed["status"] == "ready_to_freeze"
            assert resumed["gate_report"]["passed"] is True
            assert resumed["current_hocon"] is not None
            assert "test_secret_123" not in resumed["current_hocon"]
            assert "tgt_secret_456" not in resumed["current_hocon"]
            assert "${SECRET_REF:conn_" in resumed["current_hocon"]
            # HOCON 必须能被 pyhocon 合法解析，且 sink 写入影子表
            parsed_hocon = ConfigFactory.parse_string(
                resumed["current_hocon"], resolve=False
            )
            assert (
                parsed_hocon["sink"]["Jdbc"]["table"] == "dws_order_user_wide__shadow"
            )
            # 检查字段脱敏前后对比
            phone_diff = [
                d for d in resumed["field_diff"] if d["target_column"] == "phone"
            ]
            assert len(phone_diff) == 1
            assert "已脱敏" in phone_diff[0]["masking_after"]

            # 3. 角色拦截：auditor 无权冻结版本 (403)
            forbid_freeze = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/freeze",
                headers={"Authorization": f"Bearer {auditor_token}"},
                json={},
            )
            assert forbid_freeze.status_code == 403

            # 4. Maker 冻结生成不可变版本 v1（SHA256 锁定）
            v1_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/freeze",
                headers=headers,
                json={"pipeline_code": "order-user-wide"},
            )
            assert v1_resp.status_code == 201, v1_resp.text
            v1 = v1_resp.json()
            assert v1["version_no"] == 1
            assert len(v1["artifact_sha256"]) == 64
            assert v1["is_frozen"] is True
            assert v1["max_sensitivity_level"] == "L3_CONFIDENTIAL"
            assert len(v1["dag_nodes"]) >= 5

            # 5. 基于人工修订 EtlPlan（补充 city 字段）再次校验并冻结为 v2，然后对比版本 Diff
            updated_plan = dict(resumed["current_plan"])
            updated_plan["field_mappings"] = list(updated_plan["field_mappings"]) + [
                {
                    "source_table": "users",
                    "source_column": "city",
                    "target_column": "city",
                    "source_type": "TEXT",
                    "target_type": "TEXT",
                    "sensitivity_level": "L1_PUBLIC",
                }
            ]
            val_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/validate",
                headers=headers,
                json={"etl_plan": updated_plan},
            )
            assert val_resp.status_code == 200, val_resp.text

            v2_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/freeze",
                headers=headers,
                json={},
            )
            assert v2_resp.status_code == 201, v2_resp.text
            v2 = v2_resp.json()
            assert v2["version_no"] == 2
            assert v2["artifact_sha256"] != v1["artifact_sha256"]

            diff_resp = await client.get(
                f"/api/v1/projects/{project_id}/pipelines/{v1['pipeline_id']}/versions/diff",
                headers={"Authorization": f"Bearer {auditor_token}"},
                params={"from_version": 1, "to_version": 2},
            )
            assert diff_resp.status_code == 200, diff_resp.text
            diff = diff_resp.json()
            assert diff["added_fields"] == ["city"]
            assert diff["from_sha256"] == v1["artifact_sha256"]
            assert diff["to_sha256"] == v2["artifact_sha256"]
            assert len(diff["hocon_unified_diff"]) > 0


async def test_gate_auto_repair_and_unsafe_artifact_blocking(tmp_path: Path) -> None:
    ctrl_db = tmp_path / "control_studio_2.db"
    src_db = tmp_path / "src_oltp_2.db"
    tgt_db = tmp_path / "tgt_dw_2.db"
    _setup_biz_sqlite(src_db, tgt_db)

    app = create_app(
        database_url=f"sqlite+aiosqlite:///{ctrl_db}",
        llm=_RepairFakeLLM(),
    )
    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            maker_token = await _login(client, "maker_alice")
            headers = {"Authorization": f"Bearer {maker_token}"}
            src_id, tgt_id, orders_pid, users_pid, tgt_pid = (
                await _prepare_connections_and_profiles(
                    client, project_id, maker_token, src_db, tgt_db
                )
            )

            # 1. 初次生成未给 phone 配脱敏规则 -> 自动触发 repair_plan 循环修复后通过
            start_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions",
                headers=headers,
                json={
                    "pipeline_name": "repairable-pipeline",
                    "user_prompt": "将 orders 与 users 增量同步到 dws_order_user_wide",
                    "source_connection_id": src_id,
                    "target_connection_id": tgt_id,
                    "source_profile_ids": [orders_pid, users_pid],
                    "target_profile_id": tgt_pid,
                },
            )
            assert start_resp.status_code == 201, start_resp.text
            ds = start_resp.json()
            assert ds["status"] == "ready_to_freeze"
            assert ds["gate_report"]["passed"] is True
            assert len(ds["repair_history"]) == 1
            assert "PII_PROTECTION" in ds["repair_history"][0]["failed_rules"]

            # 2. 手工注入高危 DROP TABLE SQL -> 确定性门禁拦截 (422 problem+json) 且禁止冻结
            unsafe_plan = dict(ds["current_plan"])
            unsafe_plan["join_sql"] = "SELECT * FROM orders; DROP TABLE users;"
            bad_sql_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/validate",
                headers=headers,
                json={"etl_plan": unsafe_plan},
            )
            assert bad_sql_resp.status_code == 422
            assert bad_sql_resp.headers["content-type"].startswith(
                "application/problem+json"
            )
            body = bad_sql_resp.json()
            assert body["type"] == "gate-validation-failed"
            failed_codes = {
                c["rule_code"] for c in body["gate_report"]["checks"] if not c["passed"]
            }
            assert "SQL_SYNTAX_AND_READONLY" in failed_codes

            # 3. 手工注入明文密码到 HOCON -> SECRET_LEAK_GUARD 拦截 (422)
            bad_hocon = ds["current_hocon"].replace(
                f"${{SECRET_REF:conn_{src_id}}}", "plain_leaked_pw_999"
            )
            bad_hocon_resp = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/validate",
                headers=headers,
                json={"etl_plan": ds["current_plan"], "hocon_config": bad_hocon},
            )
            assert bad_hocon_resp.status_code == 422
            failed_hocon_codes = {
                c["rule_code"]
                for c in bad_hocon_resp.json()["gate_report"]["checks"]
                if not c["passed"]
            }
            assert "SECRET_LEAK_GUARD" in failed_hocon_codes

            # 4. 验证门禁失败状态的会话直接调用 /freeze 同样被服务端二次校验拒绝 (422)
            # 通过新开一个不修改即可通过、但显式把未脱敏或非法 SQL 写入会话并直接调 freeze 的场景验证，
            # 这里直接构造一个会产出 DELETE 语句的会话（通过 app.state.resources 临时切换测试 LLM）
            class _UnsafeSqlLLM:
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
                                "name": "unsafe-sql-pipeline",
                                "source_tables": ["orders"],
                                "target_table": "dws_order_user_wide",
                                "shadow_table": "dws_order_user_wide__shadow",
                                "sync_mode": "incremental",
                                "write_mode": "shadow_swap",
                                "primary_keys": ["order_id"],
                                "dedup_strategy": "unique_key_upsert",
                                "watermark_column": "updated_at",
                                "join_sql": "DELETE FROM orders",
                                "field_mappings": [
                                    {
                                        "source_table": "orders",
                                        "source_column": "order_id",
                                        "target_column": "order_id",
                                    }
                                ],
                                "quality_contract": {
                                    "error_table": "dws_order_user_wide__error",
                                    "max_reject_ratio": 0.2,
                                    "rules": [],
                                },
                            }
                        )
                    )

            app.state.resources.lm_provider._override_llm = _UnsafeSqlLLM()
            bad_session = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions",
                headers=headers,
                json={
                    "pipeline_name": "unsafe-sql-pipeline",
                    "user_prompt": "同步 orders 表",
                    "source_connection_id": src_id,
                    "target_connection_id": tgt_id,
                    "source_profile_ids": [orders_pid],
                    "target_profile_id": tgt_pid,
                },
            )
            assert bad_session.status_code == 201, bad_session.text
            bad_ds = bad_session.json()
            assert bad_ds["status"] == "gate_failed"

            refuse_freeze = await client.post(
                f"/api/v1/projects/{project_id}/studio/sessions/{bad_ds['id']}/freeze",
                headers=headers,
                json={},
            )
            assert refuse_freeze.status_code == 422
            assert refuse_freeze.json()["type"] == "gate-validation-failed"


def test_normalize_plan_dict_handles_llm_enum_variants() -> None:
    from app.studio.contracts import EtlPlan
    from app.studio.graph import _normalize_plan_dict

    raw = {
        "name": "llm-variant-test",
        "sync_mode": "incremental_sync",
        "write_mode": "shadow_swap",
        "dedup_strategy": "latest_by_watermark",
        "max_sensitivity_level": "L3_SENSITIVE",
        "field_mappings": [
            {
                "source_table": "users",
                "source_column": "phone_expr",
                "target_column": "phone",
                "sensitivity_level": "L3_SENSITIVE",
                "masking_rule": "phone_mask",
            },
            {
                "source_table": "users",
                "source_column": "secret_col",
                "target_column": "secret_hash",
                "sensitivity_level": "L4_SECRET",
                "masking_rule": "hash_sha256",
            },
        ],
        "quality_contract": {
            "error_table": "dws__error",
            "max_reject_ratio": 20,
            "rules": [],
        },
        "supervision_contract": {
            "max_reject_ratio": 20,
        },
    }
    state: dict[str, Any] = {
        "pipeline_name": "llm-variant-test",
        "source_conn_id": 1,
        "target_conn_id": 2,
        "source_profiles_meta": [{"asset_name": "users", "schema_json": []}],
        "target_profile_meta": {"asset_name": "dws_users", "schema_json": []},
    }
    normalized = _normalize_plan_dict(raw, state)  # type: ignore[arg-type]
    plan = EtlPlan.model_validate(normalized)
    assert plan.dedup_strategy.value == "last_write_wins"
    assert plan.field_mappings[0].sensitivity_level.value == "L3_CONFIDENTIAL"
    assert plan.field_mappings[1].sensitivity_level.value == "L4_RESTRICTED"
    assert plan.quality_contract.max_reject_ratio == 0.20
