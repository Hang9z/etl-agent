"""Step 3 自动化测试：PDP 风险评级、Prepare->Approve->Commit、四眼 SoD、Ed25519 Capability、防重放、Outbox 与防篡改账本。"""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from app.harness.capability import CapabilityIssuerVerifier
from app.harness.errors import CapabilityError
from app.shared.security.auth import Ed25519KeyPair
from main import create_app
from scripts.seed_demo import DEMO_PASSWORD, seed_demo_data


async def _login(client: httpx.AsyncClient, username: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": DEMO_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _setup_sqlite_tables(src_db: Path, tgt_db: Path, *, with_pii: bool = True) -> None:
    with sqlite3.connect(src_db) as conn:
        if with_pii:
            conn.execute(
                """
                CREATE TABLE users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO users VALUES (1, 'alice', '13812345678', '2026-12-01T10:00:00')"
            )
        else:
            conn.execute(
                """
                CREATE TABLE dev_metrics (
                    metric_id INTEGER PRIMARY KEY,
                    city TEXT NOT NULL,
                    pv INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO dev_metrics VALUES (1, 'beijing', 120, '2026-12-01T10:00:00')"
            )
        conn.commit()

    with sqlite3.connect(tgt_db) as conn:
        if with_pii:
            conn.execute(
                """
                CREATE TABLE dws_users_wide (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    phone TEXT,
                    updated_at TEXT
                )
                """
            )
        else:
            conn.execute(
                """
                CREATE TABLE dws_dev_metrics (
                    metric_id INTEGER PRIMARY KEY,
                    city TEXT,
                    pv INTEGER,
                    updated_at TEXT
                )
                """
            )
        conn.commit()


class _DirectPlanFakeLLM:
    """直接产出通过静态门禁 EtlPlan 的测试 LLM。"""

    def __init__(self, *, with_pii: bool = True) -> None:
        self._with_pii = with_pii

    async def ainvoke(self, messages: list[Any]) -> SimpleNamespace:
        sys_text = str(messages[0].content)
        if "解析用户的自然语言 ETL 需求" in sys_text:
            pk = ["user_id"] if self._with_pii else ["metric_id"]
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "sync_mode": "incremental",
                        "write_mode": "shadow_swap",
                        "primary_keys": pk,
                        "dedup_strategy": "unique_key_upsert",
                        "watermark_column": "updated_at",
                        "pii_policy": "mask",
                        "missing_params": [],
                    }
                )
            )

        if self._with_pii:
            plan = {
                "name": "prod-users-sync",
                "source_tables": ["users"],
                "target_table": "dws_users_wide",
                "shadow_table": "dws_users_wide__shadow",
                "sync_mode": "incremental",
                "write_mode": "shadow_swap",
                "primary_keys": ["user_id"],
                "dedup_strategy": "unique_key_upsert",
                "watermark_column": "updated_at",
                "join_sql": (
                    "SELECT user_id, username, "
                    "CONCAT(SUBSTR(phone, 1, 3), '****', SUBSTR(phone, 8)) AS phone, "
                    "updated_at FROM users"
                ),
                "field_mappings": [
                    {
                        "source_table": "users",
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
                        "source_table": "users",
                        "source_column": "updated_at",
                        "target_column": "updated_at",
                        "source_type": "TEXT",
                        "target_type": "TEXT",
                    },
                ],
                "quality_contract": {
                    "error_table": "dws_users_wide__error",
                    "max_reject_ratio": 0.2,
                    "rules": [],
                },
            }
        else:
            plan = {
                "name": "dev-metrics-sync",
                "source_tables": ["dev_metrics"],
                "target_table": "dws_dev_metrics",
                "shadow_table": "dws_dev_metrics__shadow",
                "sync_mode": "incremental",
                "write_mode": "shadow_swap",
                "primary_keys": ["metric_id"],
                "dedup_strategy": "unique_key_upsert",
                "watermark_column": "updated_at",
                "join_sql": "SELECT metric_id, city, pv, updated_at FROM dev_metrics",
                "field_mappings": [
                    {
                        "source_table": "dev_metrics",
                        "source_column": "metric_id",
                        "target_column": "metric_id",
                        "source_type": "INTEGER",
                        "target_type": "INTEGER",
                    },
                    {
                        "source_table": "dev_metrics",
                        "source_column": "city",
                        "target_column": "city",
                        "source_type": "TEXT",
                        "target_type": "TEXT",
                    },
                    {
                        "source_table": "dev_metrics",
                        "source_column": "pv",
                        "target_column": "pv",
                        "source_type": "INTEGER",
                        "target_type": "INTEGER",
                    },
                    {
                        "source_table": "dev_metrics",
                        "source_column": "updated_at",
                        "target_column": "updated_at",
                        "source_type": "TEXT",
                        "target_type": "TEXT",
                    },
                ],
                "quality_contract": {
                    "error_table": "dws_dev_metrics__error",
                    "max_reject_ratio": 0.2,
                    "rules": [],
                },
            }
        return SimpleNamespace(content=json.dumps(plan, ensure_ascii=False))


async def _create_and_freeze_version(
    client: httpx.AsyncClient,
    project_id: int,
    maker_token: str,
    src_db: Path,
    tgt_db: Path,
    *,
    src_table: str,
    tgt_table: str,
    pipeline_name: str,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {maker_token}"}
    src_resp = await client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers=headers,
        json={
            "name": f"src_{pipeline_name}",
            "source_type": "sqlite",
            "config": {"path": str(src_db), "user": "reader"},
            "secret": "src_pw",
        },
    )
    assert src_resp.status_code == 201, src_resp.text
    src_id = src_resp.json()["id"]

    tgt_resp = await client.post(
        f"/api/v1/projects/{project_id}/connections",
        headers=headers,
        json={
            "name": f"tgt_{pipeline_name}",
            "source_type": "sqlite",
            "config": {"path": str(tgt_db), "user": "writer"},
            "secret": "tgt_pw",
        },
    )
    assert tgt_resp.status_code == 201, tgt_resp.text
    tgt_id = tgt_resp.json()["id"]

    p_src = await client.post(
        f"/api/v1/projects/{project_id}/connections/{src_id}/profile",
        headers=headers,
        json={"asset_name": src_table, "sample_limit": 5},
    )
    assert p_src.status_code == 201, p_src.text

    p_tgt = await client.post(
        f"/api/v1/projects/{project_id}/connections/{tgt_id}/profile",
        headers=headers,
        json={"asset_name": tgt_table, "sample_limit": 5},
    )
    assert p_tgt.status_code == 201, p_tgt.text

    ds_resp = await client.post(
        f"/api/v1/projects/{project_id}/studio/sessions",
        headers=headers,
        json={
            "pipeline_name": pipeline_name,
            "user_prompt": f"同步 {src_table} 到 {tgt_table}",
            "source_connection_id": src_id,
            "target_connection_id": tgt_id,
            "source_profile_ids": [p_src.json()["id"]],
            "target_profile_id": p_tgt.json()["id"],
        },
    )
    assert ds_resp.status_code == 201, ds_resp.text
    ds = ds_resp.json()
    assert ds["status"] == "ready_to_freeze", ds

    fr_resp = await client.post(
        f"/api/v1/projects/{project_id}/studio/sessions/{ds['id']}/freeze",
        headers=headers,
        json={},
    )
    assert fr_resp.status_code == 201, fr_resp.text
    return fr_resp.json()


async def test_harness_prepare_sod_approve_commit_replay_and_ledger(
    tmp_path: Path,
) -> None:
    ctrl_db = tmp_path / "control_harness_1.db"
    src_db = tmp_path / "src_h1.db"
    tgt_db = tmp_path / "tgt_h1.db"
    _setup_sqlite_tables(src_db, tgt_db, with_pii=True)

    app = create_app(
        database_url=f"sqlite+aiosqlite:///{ctrl_db}",
        llm=_DirectPlanFakeLLM(with_pii=True),
    )

    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            maker_token = await _login(client, "maker_alice")
            data_checker_token = await _login(client, "data_checker_bob")
            sec_checker_token = await _login(client, "sec_checker_carol")
            operator_token = await _login(client, "operator_dave")
            auditor_token = await _login(client, "auditor_eve")

            version = await _create_and_freeze_version(
                client,
                project_id,
                maker_token,
                src_db,
                tgt_db,
                src_table="users",
                tgt_table="dws_users_wide",
                pipeline_name="prod-users-sync",
            )

            # 1. Prepare 阶段：生成 P1_HIGH 准备单（需四眼双审），且不产生 ExecutionRun
            prep_resp = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations",
                headers={"Authorization": f"Bearer {maker_token}"},
                json={"pipeline_version_id": version["id"]},
            )
            assert prep_resp.status_code == 201, prep_resp.text
            prep = prep_resp.json()
            assert prep["risk_level"] == "P1_HIGH"
            assert prep["policy_decision"] == "require_dual_approval"
            assert prep["status"] == "pending_approval"
            assert {s["slot_role"] for s in prep["approval_slots"]} == {
                "data_checker",
                "security_checker",
            }
            runs_before = await client.get(
                f"/api/v1/projects/{project_id}/harness/runs",
                headers={"Authorization": f"Bearer {auditor_token}"},
            )
            assert runs_before.json() == []

            # 2. SoD 校验 A：即便给申请人 alice 追加 data_checker 角色，也严禁自批 (403 sod-violation)
            with sqlite3.connect(ctrl_db) as raw_conn:
                alice_id = raw_conn.execute(
                    "SELECT id FROM users WHERE username='maker_alice'"
                ).fetchone()[0]
                bob_id = raw_conn.execute(
                    "SELECT id FROM users WHERE username='data_checker_bob'"
                ).fetchone()[0]
                raw_conn.execute(
                    "INSERT INTO project_members (project_id, user_id, role, created_at) "
                    "VALUES (?, ?, 'data_checker', CURRENT_TIMESTAMP)",
                    (project_id, alice_id),
                )
                raw_conn.execute(
                    "INSERT INTO project_members (project_id, user_id, role, created_at) "
                    "VALUES (?, ?, 'security_checker', CURRENT_TIMESTAMP)",
                    (project_id, bob_id),
                )
                raw_conn.commit()

            self_approve = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/approve",
                headers={"Authorization": f"Bearer {maker_token}"},
                json={"slot_role": "data_checker", "decision": "approved"},
            )
            assert self_approve.status_code == 403
            assert self_approve.json()["type"] == "sod-violation"

            # 3. data_checker_bob 完成数据审批槽位
            app1 = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/approve",
                headers={"Authorization": f"Bearer {data_checker_token}"},
                json={
                    "slot_role": "data_checker",
                    "decision": "approved",
                    "comment": "Schema与脱敏Diff核对通过",
                },
            )
            assert app1.status_code == 200, app1.text
            assert app1.json()["status"] == "pending_approval"

            # 4. SoD 校验 B：同一审批人 bob（即使同时有 security_checker 角色）严禁兼任第二个审批槽 (403)
            dual_slot = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/approve",
                headers={"Authorization": f"Bearer {data_checker_token}"},
                json={"slot_role": "security_checker", "decision": "approved"},
            )
            assert dual_slot.status_code == 403
            assert dual_slot.json()["type"] == "sod-violation"

            # 5. 未全部审批通过前提前 Commit -> 409 拦截
            premature = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/commit",
                headers={"Authorization": f"Bearer {operator_token}"},
                json={},
            )
            assert premature.status_code == 409

            # 6. security_checker_carol 完成安全审批槽位 -> 准备单状态流转为 approved
            app2 = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/approve",
                headers={"Authorization": f"Bearer {sec_checker_token}"},
                json={
                    "slot_role": "security_checker",
                    "decision": "approved",
                    "comment": "Secret占位与回滚方案审查通过",
                },
            )
            assert app2.status_code == 200, app2.text
            assert app2.json()["status"] == "approved"

            # 7. Maker 无权执行 Commit (403)
            forbid_commit = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/commit",
                headers={"Authorization": f"Bearer {maker_token}"},
                json={},
            )
            assert forbid_commit.status_code == 403

            # 8. Operator 执行 Commit：原子创建 ExecutionRun + OutboxEvent + ConsumedCapability + Ledger
            commit_resp = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/commit",
                headers={"Authorization": f"Bearer {operator_token}"},
                json={"note": "投产发布验证"},
            )
            assert commit_resp.status_code == 201, commit_resp.text
            committed = commit_resp.json()
            assert committed["preparation"]["status"] == "committed"
            assert committed["execution_run"]["status"] == "queued"
            assert committed["execution_run"]["capability_jti"] == committed["capability_jti"]
            cap_token = committed["capability_token"]

            outbox_resp = await client.get(
                f"/api/v1/projects/{project_id}/harness/outbox",
                headers={"Authorization": f"Bearer {auditor_token}"},
            )
            assert outbox_resp.status_code == 200
            outbox_list = outbox_resp.json()
            assert len(outbox_list) == 1
            assert outbox_list[0]["status"] == "pending"
            assert outbox_list[0]["payload_json"]["capability_jti"] == committed["capability_jti"]

            # 9. Replay Guard 与伪造令牌拦截
            replay_resp = await client.post(
                f"/api/v1/projects/{project_id}/harness/broker/consume",
                headers={"Authorization": f"Bearer {operator_token}"},
                json={"capability_token": cap_token},
            )
            assert replay_resp.status_code == 409
            assert replay_resp.json()["type"] == "capability-replay-detected"

            forged_token = cap_token[:-4] + ("AAAA" if not cap_token.endswith("AAAA") else "BBBB")
            forged_resp = await client.post(
                f"/api/v1/projects/{project_id}/harness/broker/consume",
                headers={"Authorization": f"Bearer {operator_token}"},
                json={"capability_token": forged_token},
            )
            assert forged_resp.status_code == 403
            assert forged_resp.json()["type"] == "capability-invalid"

            # 单元级验证过期 Capability 与不匹配制品摘要均拒绝
            cap_mgr = CapabilityIssuerVerifier(Ed25519KeyPair.from_pem_or_generate())
            exp_tok, _, _ = cap_mgr.issue(
                project_id=1,
                preparation_id=1,
                pipeline_version_id=1,
                tool_intent="pipeline_execute",
                subject_user_id=1,
                environment="prod",
                artifact_sha256="a" * 64,
                input_fingerprint_sha256="b" * 64,
                ttl_seconds=-10,
            )
            try:
                cap_mgr.verify(exp_tok)
                raise AssertionError("过期 Capability 理应抛出 CapabilityError")
            except CapabilityError:
                pass

            valid_tok, _, _ = cap_mgr.issue(
                project_id=1,
                preparation_id=1,
                pipeline_version_id=1,
                tool_intent="pipeline_execute",
                subject_user_id=1,
                environment="prod",
                artifact_sha256="a" * 64,
                input_fingerprint_sha256="b" * 64,
            )
            try:
                cap_mgr.verify(valid_tok, expected_artifact_sha256="c" * 64)
                raise AssertionError("artifact_sha256 不匹配理应抛出 CapabilityError")
            except CapabilityError:
                pass

            # 10. Evidence Ledger 全链路哈希与 Ed25519 验签 + 篡改检测
            verify_ok = await client.get(
                f"/api/v1/projects/{project_id}/harness/ledger/verify",
                headers={"Authorization": f"Bearer {auditor_token}"},
            )
            assert verify_ok.status_code == 200
            v_data = verify_ok.json()
            assert v_data["valid"] is True
            assert v_data["total_entries"] == 4

            # 直接在 DB 篡改第 2 条账本的 payload_json -> verify 立即检出断链/篡改
            with sqlite3.connect(ctrl_db) as raw_conn:
                raw_conn.execute(
                    "UPDATE evidence_ledger SET payload_json='{\"tampered\":true}' "
                    "WHERE project_id=? AND seq_no=2",
                    (project_id,),
                )
                raw_conn.commit()

            verify_tampered = await client.get(
                f"/api/v1/projects/{project_id}/harness/ledger/verify",
                headers={"Authorization": f"Bearer {auditor_token}"},
            )
            assert verify_tampered.status_code == 200
            t_data = verify_tampered.json()
            assert t_data["valid"] is False
            assert t_data["broken_at_seq"] == 2


async def test_pdp_tiers_tamper_deny_rejection_and_dev_auto_allow(
    tmp_path: Path,
) -> None:
    ctrl_db = tmp_path / "control_harness_2.db"
    src_db = tmp_path / "src_h2.db"
    tgt_db = tmp_path / "tgt_h2.db"
    _setup_sqlite_tables(src_db, tgt_db, with_pii=True)

    app = create_app(
        database_url=f"sqlite+aiosqlite:///{ctrl_db}",
        llm=_DirectPlanFakeLLM(with_pii=True),
    )

    async with app.router.lifespan_context(app):
        project_id = await seed_demo_data(app.state.resources.db)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            maker_token = await _login(client, "maker_alice")
            data_checker_token = await _login(client, "data_checker_bob")
            operator_token = await _login(client, "operator_dave")
            auditor_token = await _login(client, "auditor_eve")

            version = await _create_and_freeze_version(
                client,
                project_id,
                maker_token,
                src_db,
                tgt_db,
                src_table="users",
                tgt_table="dws_users_wide",
                pipeline_name="prod-tamper-check",
            )

            # 1. 数据库内直接篡改 PipelineVersion HOCON -> PDP P0 阻断且写入 POLICY_DENIED 账本
            orig_hocon = version["hocon_config"]
            with sqlite3.connect(ctrl_db) as raw_conn:
                raw_conn.execute(
                    "UPDATE pipeline_versions SET hocon_config=? WHERE id=?",
                    (orig_hocon + "\n# tampered", version["id"]),
                )
                raw_conn.commit()

            deny_resp = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations",
                headers={"Authorization": f"Bearer {maker_token}"},
                json={"pipeline_version_id": version["id"]},
            )
            assert deny_resp.status_code == 403
            assert deny_resp.json()["type"] == "policy-denied"
            assert deny_resp.json()["risk_level"] == "P0_CRITICAL"

            ledger_resp = await client.get(
                f"/api/v1/projects/{project_id}/harness/ledger",
                headers={"Authorization": f"Bearer {auditor_token}"},
            )
            assert ledger_resp.status_code == 200
            assert any(e["event_type"] == "POLICY_DENIED" for e in ledger_resp.json())

            # 2. 恢复原始 HOCON，发起 Prepare 后由 data_checker 驳回 -> 状态为 rejected 且禁止 Commit
            with sqlite3.connect(ctrl_db) as raw_conn:
                raw_conn.execute(
                    "UPDATE pipeline_versions SET hocon_config=? WHERE id=?",
                    (orig_hocon, version["id"]),
                )
                raw_conn.commit()

            prep_resp = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations",
                headers={"Authorization": f"Bearer {maker_token}"},
                json={"pipeline_version_id": version["id"]},
            )
            assert prep_resp.status_code == 201
            prep = prep_resp.json()

            rej_resp = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/approve",
                headers={"Authorization": f"Bearer {data_checker_token}"},
                json={
                    "slot_role": "data_checker",
                    "decision": "rejected",
                    "comment": "字段映射需要补充",
                },
            )
            assert rej_resp.status_code == 200
            assert rej_resp.json()["status"] == "rejected"

            commit_rejected = await client.post(
                f"/api/v1/projects/{project_id}/harness/preparations/{prep['id']}/commit",
                headers={"Authorization": f"Bearer {operator_token}"},
                json={},
            )
            assert commit_rejected.status_code == 409

            # 3. dev 环境 + L1/L2 非敏感表 -> PDP P3_LOW 直接放行（0 审批槽），可立即 Commit
            dev_src = tmp_path / "src_dev.db"
            dev_tgt = tmp_path / "tgt_dev.db"
            _setup_sqlite_tables(dev_src, dev_tgt, with_pii=False)
            app.state.resources.lm_provider._override_llm = _DirectPlanFakeLLM(
                with_pii=False
            )

            dev_proj = await client.post(
                "/api/v1/projects",
                headers={"Authorization": f"Bearer {maker_token}"},
                json={
                    "code": "dev-sandbox",
                    "name": "开发沙箱",
                    "environment": "dev",
                },
            )
            assert dev_proj.status_code == 201
            dev_pid = dev_proj.json()["id"]

            with sqlite3.connect(ctrl_db) as raw_conn:
                op_id = raw_conn.execute(
                    "SELECT id FROM users WHERE username='operator_dave'"
                ).fetchone()[0]
                raw_conn.execute(
                    "INSERT INTO project_members (project_id, user_id, role, created_at) "
                    "VALUES (?, ?, 'operator', CURRENT_TIMESTAMP)",
                    (dev_pid, op_id),
                )
                raw_conn.commit()

            dev_ver = await _create_and_freeze_version(
                client,
                dev_pid,
                maker_token,
                dev_src,
                dev_tgt,
                src_table="dev_metrics",
                tgt_table="dws_dev_metrics",
                pipeline_name="dev-metrics-sync",
            )
            dev_prep_resp = await client.post(
                f"/api/v1/projects/{dev_pid}/harness/preparations",
                headers={"Authorization": f"Bearer {maker_token}"},
                json={"pipeline_version_id": dev_ver["id"]},
            )
            assert dev_prep_resp.status_code == 201, dev_prep_resp.text
            dev_prep = dev_prep_resp.json()
            assert dev_prep["risk_level"] == "P3_LOW"
            assert dev_prep["policy_decision"] == "allow"
            assert dev_prep["approval_slots"] == []
            assert dev_prep["status"] == "approved"

            dev_commit = await client.post(
                f"/api/v1/projects/{dev_pid}/harness/preparations/{dev_prep['id']}/commit",
                headers={"Authorization": f"Bearer {operator_token}"},
                json={},
            )
            assert dev_commit.status_code == 201, dev_commit.text
            assert dev_commit.json()["execution_run"]["status"] == "queued"
