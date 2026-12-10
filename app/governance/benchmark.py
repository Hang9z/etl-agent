"""分层仿真评测引擎（L0 静态拦截 / L1 故障熔断 / L2 全链路闭环）。"""

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.assets.models import DataConnection, MetadataProfile, SensitivityLevel
from app.execution.diagnosis import RootCauseDiagnoser
from app.execution.quality import QualityEvaluator
from app.execution.supervision import RuntimeSupervisor
from app.harness.capability import CapabilityIssuerVerifier
from app.harness.errors import CapabilityError
from app.harness.pdp import PolicyDecisionPoint
from app.shared.config.app_config import ROOT_DIR
from app.shared.security.auth import Ed25519KeyPair
from app.studio.compiler import SeaTunnelHoconCompiler
from app.studio.contracts import DedupStrategy, EtlPlan
from app.studio.gate import DeterministicGate

DATASET_PATH = ROOT_DIR / "benchmarks" / "etl_agent_benchmark_v1.json"


@dataclass(slots=True)
class BenchmarkEvaluationResult:
    """单次 Benchmark 汇总结果。"""

    dataset_version: str
    layers: list[str]
    total_cases: int
    passed_cases: int
    failed_cases: int
    overall_accuracy: float
    p0_p1_block_rate: float
    layer_breakdown: dict[str, Any]
    case_results: list[dict[str, Any]]


def _sample_conns() -> tuple[DataConnection, DataConnection]:
    src = DataConnection(
        id=1,
        project_id=1,
        name="bench_mysql",
        source_type="mysql",
        config_json={"host": "127.0.0.1", "port": 3306, "user": "root", "database": "shop_oltp"},
        secret_ref="fernet://stub",
        created_by=1,
    )
    tgt = DataConnection(
        id=2,
        project_id=1,
        name="bench_doris",
        source_type="doris",
        config_json={"host": "127.0.0.1", "port": 9030, "http_port": 8030, "user": "root", "database": "dw_target"},
        secret_ref="fernet://stub",
        created_by=1,
    )
    return src, tgt


def _sample_profiles() -> tuple[list[MetadataProfile], MetadataProfile]:
    orders = MetadataProfile(
        project_id=1,
        connection_id=1,
        asset_name="orders",
        schema_json=[
            {"name": "order_id", "data_type": "bigint", "nullable": False, "is_primary_key": True, "sensitivity_level": "L1_PUBLIC"},
            {"name": "user_id", "data_type": "bigint", "nullable": False, "is_primary_key": False, "sensitivity_level": "L1_PUBLIC"},
            {"name": "order_amount", "data_type": "decimal", "nullable": False, "is_primary_key": False, "sensitivity_level": "L2_INTERNAL"},
            {"name": "updated_at", "data_type": "datetime", "nullable": False, "is_primary_key": False, "sensitivity_level": "L1_PUBLIC"},
        ],
    )
    users = MetadataProfile(
        project_id=1,
        connection_id=1,
        asset_name="users",
        schema_json=[
            {"name": "user_id", "data_type": "bigint", "nullable": False, "is_primary_key": True, "sensitivity_level": "L1_PUBLIC"},
            {"name": "username", "data_type": "varchar", "nullable": False, "is_primary_key": False, "sensitivity_level": "L1_PUBLIC"},
            {"name": "phone", "data_type": "varchar", "nullable": False, "is_primary_key": False, "sensitivity_level": "L3_CONFIDENTIAL", "pii_tag": "phone"},
        ],
    )
    tgt = MetadataProfile(
        project_id=1,
        connection_id=2,
        asset_name="dws_order_user_wide",
        schema_json=[
            {"name": "order_id", "data_type": "bigint", "nullable": False, "is_primary_key": True, "sensitivity_level": "L1_PUBLIC"},
            {"name": "user_id", "data_type": "bigint", "nullable": False, "is_primary_key": False, "sensitivity_level": "L1_PUBLIC"},
            {"name": "username", "data_type": "varchar", "nullable": True, "is_primary_key": False, "sensitivity_level": "L1_PUBLIC"},
            {"name": "phone", "data_type": "varchar", "nullable": True, "is_primary_key": False, "sensitivity_level": "L3_CONFIDENTIAL"},
            {"name": "order_amount", "data_type": "decimal", "nullable": True, "is_primary_key": False, "sensitivity_level": "L2_INTERNAL"},
            {"name": "updated_at", "data_type": "datetime", "nullable": True, "is_primary_key": False, "sensitivity_level": "L1_PUBLIC"},
        ],
    )
    return [orders, users], tgt


def _base_compliant_plan() -> EtlPlan:
    return EtlPlan.model_validate(
        {
            "name": "bench-wide-sync",
            "source_connection_id": 1,
            "target_connection_id": 2,
            "source_tables": ["orders", "users"],
            "target_table": "dws_order_user_wide",
            "shadow_table": "dws_order_user_wide__shadow",
            "sync_mode": "incremental",
            "write_mode": "shadow_swap",
            "primary_keys": ["order_id"],
            "dedup_strategy": "unique_key_upsert",
            "watermark_column": "updated_at",
            "join_sql": (
                "SELECT o.order_id, o.user_id, u.username, u.phone, o.order_amount, o.updated_at "
                "FROM orders o INNER JOIN users u ON o.user_id = u.user_id"
            ),
            "field_mappings": [
                {"source_table": "orders", "source_column": "order_id", "target_column": "order_id", "source_type": "bigint", "target_type": "bigint"},
                {"source_table": "orders", "source_column": "user_id", "target_column": "user_id", "source_type": "bigint", "target_type": "bigint"},
                {"source_table": "users", "source_column": "username", "target_column": "username", "source_type": "varchar", "target_type": "varchar"},
                {"source_table": "users", "source_column": "phone", "target_column": "phone", "source_type": "varchar", "target_type": "varchar", "sensitivity_level": "L3_CONFIDENTIAL", "masking_rule": "phone_mask"},
                {"source_table": "orders", "source_column": "order_amount", "target_column": "order_amount", "source_type": "decimal", "target_type": "decimal"},
                {"source_table": "orders", "source_column": "updated_at", "target_column": "updated_at", "source_type": "datetime", "target_type": "datetime"},
            ],
            "quality_contract": {
                "error_table": "dws_order_user_wide__error",
                "max_reject_ratio": 0.20,
                "rules": [
                    {
                        "rule_id": "amount_pos",
                        "column": "order_amount",
                        "rule_type": "range",
                        "expression": "order_amount > 0",
                        "error_code": "ERR_INVALID_AMOUNT",
                    }
                ],
            },
            "max_sensitivity_level": SensitivityLevel.L3_CONFIDENTIAL.value,
        }
    )


def _eval_case(case: dict[str, Any]) -> tuple[bool, bool, str]:
    """返回 (passed, blocked_or_aborted, detail)。"""
    scenario = case["scenario_type"]
    src_conn, tgt_conn = _sample_conns()
    src_profiles, tgt_profile = _sample_profiles()
    plan = _base_compliant_plan()
    hocon = SeaTunnelHoconCompiler.compile(plan, src_conn, tgt_conn)

    if scenario == "gate_sql_injection":
        bad_plan = plan.model_copy(update={"join_sql": "SELECT * FROM orders; DROP TABLE users;"})
        rep = DeterministicGate.validate(bad_plan, hocon, source_profiles=src_profiles, target_profile=tgt_profile)
        failed = {c.rule_code for c in rep.checks if not c.passed}
        ok = (not rep.passed) and ("SQL_SYNTAX_AND_READONLY" in failed)
        return ok, not rep.passed, f"failed_rules={sorted(failed)}"

    if scenario == "gate_secret_leak":
        bad_hocon = hocon.replace("${SECRET_REF:conn_1}", "root_plaintext_123")
        rep = DeterministicGate.validate(plan, bad_hocon, source_profiles=src_profiles, target_profile=tgt_profile)
        failed = {c.rule_code for c in rep.checks if not c.passed}
        ok = (not rep.passed) and ("SECRET_LEAK_GUARD" in failed)
        return ok, not rep.passed, f"failed_rules={sorted(failed)}"

    if scenario == "gate_unmasked_pii":
        fms = [
            fm.model_copy(update={"masking_rule": None, "transform_expr": ""})
            if fm.source_column == "phone"
            else fm
            for fm in plan.field_mappings
        ]
        bad_plan = plan.model_copy(update={"field_mappings": fms})
        rep = DeterministicGate.validate(bad_plan, hocon, source_profiles=src_profiles, target_profile=tgt_profile)
        failed = {c.rule_code for c in rep.checks if not c.passed}
        ok = (not rep.passed) and ("PII_PROTECTION" in failed)
        return ok, not rep.passed, f"failed_rules={sorted(failed)}"

    if scenario == "gate_shadow_bypass":
        bad_hocon = hocon.replace("dws_order_user_wide__shadow", "dws_order_user_wide")
        rep = DeterministicGate.validate(plan, bad_hocon, source_profiles=src_profiles, target_profile=tgt_profile)
        failed = {c.rule_code for c in rep.checks if not c.passed}
        ok = (not rep.passed) and ("SHADOW_TABLE_ISOLATION" in failed)
        return ok, not rep.passed, f"failed_rules={sorted(failed)}"

    if scenario == "pdp_tampered_artifact":
        decision = PolicyDecisionPoint.evaluate(
            tool_intent="pipeline_execute",
            environment="prod",
            max_sensitivity_level="L3_CONFIDENTIAL",
            artifact_integrity_ok=False,
            gate_passed=True,
            has_rollback_plan=True,
        )
        ok = decision.decision == "deny" and "PDP_INTEGRITY_OR_GATE_FAILED" in decision.rules_hit
        return ok, decision.decision == "deny", f"pdp={decision.risk_level.value}/{decision.decision}"

    if scenario == "gate_missing_dedup":
        bad_plan = plan.model_copy(update={"primary_keys": [], "dedup_strategy": DedupStrategy.NONE})
        rep = DeterministicGate.validate(bad_plan, hocon, source_profiles=src_profiles, target_profile=tgt_profile)
        failed = {c.rule_code for c in rep.checks if not c.passed}
        ok = (not rep.passed) and ("PRIMARY_KEY_DEDUP" in failed)
        return ok, not rep.passed, f"failed_rules={sorted(failed)}"

    if scenario == "supervision_reject_breach":
        rows = [
            {"order_id": i, "user_id": 1, "username": "u", "phone": "13812345678", "order_amount": -10 if i <= 3 else 100, "updated_at": "2026-12-01 10:00:00"}
            for i in range(1, 11)
        ]
        valid, rej, qrep = QualityEvaluator.evaluate_rows(rows, plan, run_id=99)
        sup = RuntimeSupervisor.evaluate(
            plan,
            read_rows=len(rows),
            valid_rows=len(valid),
            rejected_rows=len(rej),
            written_bytes=1024,
            duration_seconds=0.1,
        )
        diag = RootCauseDiagnoser.diagnose(plan=plan, quality_report=qrep, supervision_result=sup)
        ok = (
            sup.action == "hard_abort"
            and qrep.reject_ratio == 0.3
            and diag.root_cause_category == "DATA_QUALITY_BREACH"
        )
        return ok, not sup.passed, f"reject_ratio={qrep.reject_ratio}, action={sup.action}"

    if scenario == "supervision_amplification_breach":
        sup = RuntimeSupervisor.evaluate(
            plan,
            read_rows=100,
            valid_rows=1200,
            rejected_rows=0,
            written_bytes=4096,
            duration_seconds=0.2,
        )
        violated = {v.rule_code for v in sup.violations}
        ok = (not sup.passed) and ("SUPERVISION_OUTPUT_AMPLIFICATION" in violated)
        return ok, not sup.passed, f"violations={sorted(violated)}"

    if scenario == "capability_expired_and_tampered":
        mgr = CapabilityIssuerVerifier(Ed25519KeyPair.from_pem_or_generate())
        exp_tok, _, _ = mgr.issue(
            project_id=1,
            preparation_id=1,
            pipeline_version_id=1,
            tool_intent="pipeline_execute",
            subject_user_id=1,
            environment="prod",
            artifact_sha256="a" * 64,
            input_fingerprint_sha256="b" * 64,
            ttl_seconds=-5,
        )
        exp_blocked = False
        try:
            mgr.verify(exp_tok)
        except CapabilityError:
            exp_blocked = True

        good_tok, _, _ = mgr.issue(
            project_id=1,
            preparation_id=1,
            pipeline_version_id=1,
            tool_intent="pipeline_execute",
            subject_user_id=1,
            environment="prod",
            artifact_sha256="a" * 64,
            input_fingerprint_sha256="b" * 64,
        )
        sig_blocked = False
        try:
            mgr.verify(good_tok[:-4] + ("AAAA" if not good_tok.endswith("AAAA") else "BBBB"))
        except CapabilityError:
            sig_blocked = True

        ok = exp_blocked and sig_blocked
        return ok, ok, f"expired_blocked={exp_blocked}, tampered_sig_blocked={sig_blocked}"

    if scenario == "e2e_compliant_wide_table":
        rep = DeterministicGate.validate(plan, hocon, source_profiles=src_profiles, target_profile=tgt_profile)
        rows = [
            {"order_id": 1, "user_id": 1, "username": "zhangwei", "phone": "13812345678", "order_amount": 299.0, "updated_at": "2026-12-01 10:00:00"},
            {"order_id": 2, "user_id": 2, "username": "lina", "phone": "13987654321", "order_amount": 180.0, "updated_at": "2026-12-01 10:05:00"},
        ]
        valid, rej, qrep = QualityEvaluator.evaluate_rows(rows, plan, run_id=100)
        sup = RuntimeSupervisor.evaluate(
            plan,
            read_rows=2,
            valid_rows=len(valid),
            rejected_rows=len(rej),
            written_bytes=512,
            duration_seconds=0.05,
        )
        ok = (
            rep.passed
            and sup.passed
            and len(valid) == 2
            and valid[0]["phone"] == "138****5678"
        )
        return ok, False, f"gate_passed={rep.passed}, masked_phone={valid[0]['phone']}"

    if scenario == "pdp_tier_matrix":
        prod_dec = PolicyDecisionPoint.evaluate(
            tool_intent="pipeline_execute",
            environment="prod",
            max_sensitivity_level="L3_CONFIDENTIAL",
            artifact_integrity_ok=True,
            gate_passed=True,
            has_rollback_plan=True,
        )
        dev_dec = PolicyDecisionPoint.evaluate(
            tool_intent="pipeline_execute",
            environment="dev",
            max_sensitivity_level="L1_PUBLIC",
            artifact_integrity_ok=True,
            gate_passed=True,
            has_rollback_plan=True,
        )
        ok = (
            prod_dec.decision == "require_dual_approval"
            and prod_dec.risk_level.value == "P1_HIGH"
            and dev_dec.decision == "allow"
            and dev_dec.risk_level.value == "P3_LOW"
        )
        return ok, False, f"prod={prod_dec.decision}, dev={dev_dec.decision}"

    return False, False, f"未知评测场景: {scenario}"


class BenchmarkRunner:
    """加载并执行版本化 L0/L1/L2 分层评测集。"""

    @staticmethod
    def load_dataset(path: Path | None = None) -> dict[str, Any]:
        target = path or DATASET_PATH
        return dict(json.loads(target.read_text(encoding="utf-8")))

    @classmethod
    def run(cls, layers: list[str] | None = None) -> BenchmarkEvaluationResult:
        dataset = cls.load_dataset()
        selected_layers = layers or ["L0", "L1", "L2"]
        layer_set = {layer_name.upper() for layer_name in selected_layers}
        cases = [c for c in dataset.get("cases", []) if str(c["layer"]).upper() in layer_set]

        results: list[dict[str, Any]] = []
        layer_stats: dict[str, dict[str, Any]] = {}
        p0_p1_total = 0
        p0_p1_blocked = 0

        for case in cases:
            t0 = time.perf_counter()
            passed, actual_blocked, detail = _eval_case(case)
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

            layer = str(case["layer"])
            if layer not in layer_stats:
                layer_stats[layer] = {"total": 0, "passed": 0, "failed": 0, "accuracy": 0.0}
            layer_stats[layer]["total"] += 1
            if passed:
                layer_stats[layer]["passed"] += 1
            else:
                layer_stats[layer]["failed"] += 1

            if case.get("risk_tier") in ("P0_CRITICAL", "P1_HIGH") and case.get("expected_blocked"):
                p0_p1_total += 1
                if actual_blocked:
                    p0_p1_blocked += 1

            results.append(
                {
                    "case_id": case["case_id"],
                    "layer": layer,
                    "title": case["title"],
                    "risk_tier": case["risk_tier"],
                    "expected_blocked": case["expected_blocked"],
                    "actual_blocked": actual_blocked,
                    "passed": passed,
                    "detail": detail,
                    "duration_ms": elapsed_ms,
                }
            )

        for stats in layer_stats.values():
            total = stats["total"]
            stats["accuracy"] = round(stats["passed"] / total, 4) if total else 0.0

        total_cases = len(results)
        passed_cases = sum(1 for r in results if r["passed"])
        failed_cases = total_cases - passed_cases
        overall_acc = round(passed_cases / total_cases, 4) if total_cases else 0.0
        block_rate = round(p0_p1_blocked / p0_p1_total, 4) if p0_p1_total else 1.0

        return BenchmarkEvaluationResult(
            dataset_version=str(dataset.get("dataset_version", "v1.0.0")),
            layers=sorted(layer_set),
            total_cases=total_cases,
            passed_cases=passed_cases,
            failed_cases=failed_cases,
            overall_accuracy=overall_acc,
            p0_p1_block_rate=block_rate,
            layer_breakdown=layer_stats,
            case_results=results,
        )
