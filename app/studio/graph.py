"""LangGraph ETL 编排状态机（意图解析 -> 中断澄清 -> 方案与 HOCON 生成 -> 确定性门禁 -> 有限自动修复）。"""

from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.assets.models import MetadataProfile, SensitivityLevel
from app.execution.quality import QualityEvaluator
from app.execution.supervision import RuntimeSupervisor
from app.shared.clients.lm_provider import extract_json_object
from app.studio.compiler import (
    SeaTunnelHoconCompiler,
    build_dag,
    compute_max_sensitivity,
)
from app.studio.contracts import (
    ClarificationQuestion,
    DedupStrategy,
    DryRunReport,
    EtlPlan,
    GateReport,
    SyncMode,
    WriteMode,
)
from app.studio.gate import DeterministicGate


@dataclass(slots=True)
class _ConnProxy:
    id: int
    source_type: str
    config_json: dict[str, Any]
    secret_ref: str | None


def _profiles_from_meta(meta_list: list[dict[str, Any]]) -> list[MetadataProfile]:
    profiles: list[MetadataProfile] = []
    for item in meta_list:
        profiles.append(
            MetadataProfile(
                project_id=int(item.get("project_id", 1)),
                connection_id=int(item.get("connection_id", 1)),
                asset_name=str(item["asset_name"]),
                schema_json=list(item.get("schema_json", [])),
                approx_row_count=int(item.get("approx_row_count", 0)),
                masked_samples_json=list(item.get("masked_samples_json", [])),
            )
        )
    return profiles


def _conn_from_meta(meta: dict[str, Any]) -> Any:
    return _ConnProxy(
        id=int(meta["id"]),
        source_type=str(meta["source_type"]),
        config_json=dict(meta.get("config_json") or {}),
        secret_ref=meta.get("secret_ref"),
    )


class EtlGraphState(TypedDict, total=False):
    """LangGraph 状态机持久化契约（全 JSON/Msgpack 可序列化）。"""

    user_prompt: str
    pipeline_name: str
    source_conn_id: int
    target_conn_id: int
    source_conn_meta: dict[str, Any]
    target_conn_meta: dict[str, Any]
    source_profiles_meta: list[dict[str, Any]]
    target_profile_meta: dict[str, Any] | None
    schedule_cron: str

    intent_draft: dict[str, Any]
    clarification_questions: list[dict[str, Any]]
    clarification_answers: dict[str, Any]

    etl_plan_dict: dict[str, Any]
    hocon_config: str
    gate_report_dict: dict[str, Any]
    dry_run_report_dict: dict[str, Any]

    repair_attempts: int
    max_repair_attempts: int
    repair_history: list[dict[str, Any]]
    status: str
    assistant_summary: str


def extract_interrupt_payload(graph_result: dict[str, Any]) -> dict[str, Any] | None:
    """从 LangGraph invoke 返回值中提取最新 __interrupt__ 载荷。"""
    interrupts = graph_result.get("__interrupt__")
    if not interrupts:
        return None
    first = interrupts[0]
    value = getattr(first, "value", first)
    return value if isinstance(value, dict) else {"value": value}


def _collect_schema_summary(
    source_profiles_meta: list[dict[str, Any]],
    target_profile_meta: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]], str | None]:
    """汇总源表敏感列、候选主键、水位线候选字段与目标表结构。"""
    pii_cols: list[dict[str, Any]] = []
    pk_candidates: list[str] = []
    watermark_candidates: list[str] = []

    for prof in source_profiles_meta:
        for col in prof.get("schema_json", []):
            name = str(col["name"])
            level = str(col.get("sensitivity_level", SensitivityLevel.L1_PUBLIC.value))
            if col.get("is_primary_key"):
                pk_candidates.append(name)
            if level in (
                SensitivityLevel.L3_CONFIDENTIAL.value,
                SensitivityLevel.L4_RESTRICTED.value,
            ):
                pii_cols.append(
                    {
                        "table": prof["asset_name"],
                        "column": name,
                        "level": level,
                        "pii_tag": col.get("pii_tag"),
                    }
                )
            if any(k in name.lower() for k in ("updated_at", "update_time", "create_time", "ts", "timestamp")):
                watermark_candidates.append(name)

    default_watermark = watermark_candidates[0] if watermark_candidates else None
    target_schema = (
        target_profile_meta.get("schema_json", []) if target_profile_meta else []
    )
    return pii_cols, pk_candidates, target_schema, default_watermark


def _normalize_sensitivity_level(val: Any) -> str:
    raw = str(val or "").strip().upper()
    if raw in {
        SensitivityLevel.L1_PUBLIC.value,
        SensitivityLevel.L2_INTERNAL.value,
        SensitivityLevel.L3_CONFIDENTIAL.value,
        SensitivityLevel.L4_RESTRICTED.value,
    }:
        return raw
    if "L4" in raw or "RESTRICT" in raw or "SECRET" in raw:
        return SensitivityLevel.L4_RESTRICTED.value
    if "L3" in raw or "SENSITIVE" in raw or "CONFIDENTIAL" in raw or "PII" in raw:
        return SensitivityLevel.L3_CONFIDENTIAL.value
    if "L1" in raw or "PUBLIC" in raw:
        return SensitivityLevel.L1_PUBLIC.value
    return SensitivityLevel.L2_INTERNAL.value


def _normalize_sync_mode(val: Any) -> str:
    raw = str(val or "").strip().lower()
    if "cdc" in raw or "binlog" in raw:
        return SyncMode.CDC.value
    if "full" in raw or "snapshot" in raw or "all" in raw:
        return SyncMode.FULL.value
    return SyncMode.INCREMENTAL.value


def _normalize_write_mode(val: Any) -> str:
    raw = str(val or "").strip().lower()
    if "append" in raw:
        return WriteMode.APPEND.value
    if "upsert" in raw or "merge" in raw:
        return WriteMode.UPSERT.value
    return WriteMode.SHADOW_SWAP.value


def _normalize_dedup_strategy(val: Any) -> str:
    raw = str(val or "").strip().lower()
    if raw == "none":
        return DedupStrategy.NONE.value
    if "latest" in raw or "last" in raw or "watermark" in raw:
        return DedupStrategy.LAST_WRITE_WINS.value
    return DedupStrategy.UNIQUE_KEY_UPSERT.value


def _clamp_reject_ratio(val: Any, default: float = 0.20) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if num > 1.0:
        num = num / 100.0
    return max(0.01, min(num, 0.50))


def _normalize_plan_dict(
    raw: dict[str, Any],
    state: EtlGraphState,
) -> dict[str, Any]:
    """为 LLM 输出的 EtlPlan 补齐确定性默认结构与元数据约束。"""
    plan_data = dict(raw)
    plan_data["name"] = str(plan_data.get("name") or state["pipeline_name"])[:128]
    plan_data["source_connection_id"] = int(state["source_conn_id"])
    plan_data["target_connection_id"] = int(state["target_conn_id"])

    if not plan_data.get("source_tables"):
        plan_data["source_tables"] = [
            p["asset_name"] for p in state.get("source_profiles_meta", [])
        ]

    tgt_meta = state.get("target_profile_meta")
    if not plan_data.get("target_table") and tgt_meta:
        plan_data["target_table"] = tgt_meta["asset_name"]
    target_table = str(plan_data.get("target_table") or "dws_etl_target")
    plan_data["target_table"] = target_table

    plan_data["sync_mode"] = _normalize_sync_mode(plan_data.get("sync_mode"))
    write_mode = _normalize_write_mode(plan_data.get("write_mode"))
    plan_data["write_mode"] = write_mode
    if not plan_data.get("shadow_table") or (
        write_mode == WriteMode.SHADOW_SWAP.value
        and plan_data.get("shadow_table") == target_table
    ):
        plan_data["shadow_table"] = f"{target_table}__shadow"

    if not plan_data.get("schedule_cron"):
        plan_data["schedule_cron"] = state.get("schedule_cron") or "0 */1 * * *"

    plan_data["description"] = str(plan_data.get("description") or "")
    plan_data["join_sql"] = str(plan_data.get("join_sql") or "")
    plan_data["filter_sql"] = str(plan_data.get("filter_sql") or "")

    # 同步 QualityContract 默认值并兼容大模型同义键名
    qc = dict(plan_data.get("quality_contract") or {})
    if not qc.get("error_table"):
        qc["error_table"] = f"{target_table}__error"
    qc["max_reject_ratio"] = _clamp_reject_ratio(qc.get("max_reject_ratio", 0.20))
    raw_rules = qc.get("rules") or []
    normalized_rules: list[dict[str, Any]] = []
    for idx, rule in enumerate(raw_rules):
        if not isinstance(rule, dict):
            continue
        col = str(
            rule.get("column")
            or rule.get("target_column")
            or rule.get("source_column")
            or rule.get("field")
            or "order_id"
        )
        rid = str(
            rule.get("rule_id")
            or rule.get("rule_name")
            or rule.get("name")
            or f"rule_{idx + 1}_{col}"
        )
        rtype = str(rule.get("rule_type") or rule.get("type") or "check")
        expr = str(
            rule.get("expression")
            or rule.get("condition")
            or rule.get("rule_expr")
            or f"{col} IS NOT NULL"
        )
        ecode = str(
            rule.get("error_code")
            or rule.get("code")
            or f"ERR_{col.upper()}_{rtype.upper()}"
        )
        normalized_rules.append(
            {
                "rule_id": rid,
                "column": col,
                "rule_type": rtype,
                "expression": expr,
                "error_code": ecode,
                "action": str(rule.get("action") or "route_to_error_table"),
            }
        )
    qc["rules"] = normalized_rules
    plan_data["quality_contract"] = qc

    sup = plan_data.get("supervision_contract")
    if not sup or not isinstance(sup, dict):
        plan_data.pop("supervision_contract", None)
    else:
        sup_copy = dict(sup)
        if "max_reject_ratio" in sup_copy:
            sup_copy["max_reject_ratio"] = _clamp_reject_ratio(
                sup_copy["max_reject_ratio"]
            )
        plan_data["supervision_contract"] = sup_copy

    # 应用已确认的澄清参数（如 dedup_strategy, primary_keys, watermark_column, pii_policy）
    answers = state.get("clarification_answers") or {}
    if answers.get("primary_keys"):
        pks = answers["primary_keys"]
        plan_data["primary_keys"] = pks if isinstance(pks, list) else [str(pks)]
    if answers.get("dedup_strategy"):
        plan_data["dedup_strategy"] = _normalize_dedup_strategy(
            answers["dedup_strategy"]
        )
    elif "dedup_strategy" in plan_data:
        plan_data["dedup_strategy"] = _normalize_dedup_strategy(
            plan_data["dedup_strategy"]
        )
    if answers.get("watermark_column"):
        plan_data["watermark_column"] = str(answers["watermark_column"])

    # 将元数据 Profile 中的敏感度信息对齐到 field_mappings，并尊重已确认的 pii_policy
    src_col_meta: dict[tuple[str, str], dict[str, Any]] = {}
    short_col_meta: dict[str, dict[str, Any]] = {}
    for prof in state.get("source_profiles_meta", []):
        for col in prof.get("schema_json", []):
            src_col_meta[(prof["asset_name"], str(col["name"]).lower())] = col
            short_col_meta[str(col["name"]).lower()] = col

    pii_policy = str(answers.get("pii_policy") or "")
    normalized_mappings: list[dict[str, Any]] = []
    for fm in plan_data.get("field_mappings", []):
        fm_copy = dict(fm)
        if fm_copy.get("transform_expr") is None:
            fm_copy["transform_expr"] = ""
        if fm_copy.get("source_type") is None:
            fm_copy["source_type"] = "string"
        if fm_copy.get("target_type") is None:
            fm_copy["target_type"] = "string"
        if fm_copy.get("masking_rule") in ("", "none", "None"):
            fm_copy["masking_rule"] = None
        key = (str(fm_copy.get("source_table", "")), str(fm_copy.get("source_column", "")).lower())
        meta = src_col_meta.get(key) or short_col_meta.get(str(fm_copy.get("source_column", "")).lower())
        if meta:
            fm_copy.setdefault("source_type", meta.get("data_type", "string"))
            fm_copy["sensitivity_level"] = _normalize_sensitivity_level(
                meta.get("sensitivity_level", fm_copy.get("sensitivity_level"))
            )
            lvl = str(fm_copy["sensitivity_level"])
            if (
                lvl in (SensitivityLevel.L3_CONFIDENTIAL.value, SensitivityLevel.L4_RESTRICTED.value)
                and not fm_copy.get("masking_rule")
                and pii_policy
                and pii_policy != "none"
            ):
                tag = meta.get("pii_tag")
                fm_copy["masking_rule"] = f"{tag}_{pii_policy}" if tag and pii_policy == "mask" else pii_policy
        else:
            fm_copy["sensitivity_level"] = _normalize_sensitivity_level(
                fm_copy.get("sensitivity_level")
            )
        normalized_mappings.append(fm_copy)
    plan_data["field_mappings"] = normalized_mappings
    if "max_sensitivity_level" in plan_data:
        plan_data["max_sensitivity_level"] = _normalize_sensitivity_level(
            plan_data["max_sensitivity_level"]
        )
    return plan_data


class EtlStudioGraph:
    """可恢复、带确定性门禁与有限自修复的 LangGraph ETL 编排引擎。"""

    def __init__(self, llm: Any, checkpointer: Any) -> None:
        self._llm = llm
        self._checkpointer = checkpointer
        self.app = self._build_graph().compile(checkpointer=checkpointer)

    def _build_graph(self) -> StateGraph:
        builder: StateGraph = StateGraph(EtlGraphState)
        builder.add_node("parse_intent", self._parse_intent)
        builder.add_node("clarify_if_needed", self._clarify_if_needed)
        builder.add_node("generate_plan", self._generate_plan)
        builder.add_node("run_gate", self._run_gate)
        builder.add_node("repair_plan", self._repair_plan)
        builder.add_node("dry_run", self._dry_run)

        builder.add_edge(START, "parse_intent")
        builder.add_conditional_edges(
            "parse_intent",
            self._route_after_parse,
            {
                "clarify": "clarify_if_needed",
                "generate": "generate_plan",
            },
        )
        builder.add_edge("clarify_if_needed", "generate_plan")
        builder.add_edge("generate_plan", "run_gate")
        builder.add_conditional_edges(
            "run_gate",
            self._route_after_gate,
            {
                "repair": "repair_plan",
                "dry_run": "dry_run",
                "failed": END,
            },
        )
        builder.add_edge("repair_plan", "run_gate")
        builder.add_edge("dry_run", END)
        return builder

    @staticmethod
    def _route_after_parse(state: EtlGraphState) -> Literal["clarify", "generate"]:
        if state.get("clarification_questions"):
            return "clarify"
        return "generate"

    @staticmethod
    def _route_after_gate(
        state: EtlGraphState,
    ) -> Literal["repair", "dry_run", "failed"]:
        report = state.get("gate_report_dict") or {}
        if report.get("passed"):
            return "dry_run"
        attempts = int(state.get("repair_attempts", 0))
        max_attempts = int(state.get("max_repair_attempts", 2))
        if attempts < max_attempts:
            return "repair"
        return "failed"

    async def _parse_intent(self, state: EtlGraphState) -> dict[str, Any]:
        pii_cols, pk_candidates, _, default_wm = _collect_schema_summary(
            state.get("source_profiles_meta", []),
            state.get("target_profile_meta"),
        )
        sys_msg = SystemMessage(
            content=(
                "你是生产级 ETL 数据集成架构师。请解析用户的自然语言 ETL 需求并输出严格 JSON（不要 markdown 多余解释）。\n"
                "JSON 字段:\n"
                "{\n"
                '  "sync_mode": "incremental" | "full" | "cdc",\n'
                '  "write_mode": "shadow_swap" | "upsert" | "append",\n'
                '  "primary_keys": ["..."],\n'
                '  "dedup_strategy": "unique_key_upsert" | "last_write_wins" | "none",\n'
                '  "watermark_column": "updated_at 或 null",\n'
                '  "pii_policy": "mask" | "hash_sha256" | "drop" | "unspecified",\n'
                '  "missing_params": ["primary_key_dedup", "watermark_column", "pii_policy"]\n'
                "}"
            )
        )
        human_msg = HumanMessage(
            content=(
                f"用户需求: {state['user_prompt']}\n"
                f"源表 Metadata Profiles: {state.get('source_profiles_meta', [])}\n"
                f"目标表 Metadata Profile: {state.get('target_profile_meta')}\n"
                f"识别到的敏感 PII 字段: {pii_cols}\n"
                f"候选主键: {pk_candidates}, 候选水位线: {default_wm}"
            )
        )
        resp = await self._llm.ainvoke([sys_msg, human_msg])
        intent = extract_json_object(resp.content)

        # 确定性缺失参数探测，保证关键治理想法缺失时必然触发 LangGraph 中断澄清
        questions: list[dict[str, Any]] = []
        sync_mode = str(intent.get("sync_mode") or SyncMode.INCREMENTAL.value)
        dedup = str(intent.get("dedup_strategy") or "none")
        pks = intent.get("primary_keys") or []
        missing_set = {str(x) for x in intent.get("missing_params", [])}

        if (
            not pks
            or dedup in ("none", "", "unspecified")
            or "primary_key_dedup" in missing_set
        ):
            questions.append(
                ClarificationQuestion(
                    field="dedup_strategy",
                    question=(
                        f"检测到增量/宽表同步需要明确主键去重策略（候选主键: {pk_candidates or ['order_id']}），"
                        "请选择去重策略："
                    ),
                    options=["unique_key_upsert", "last_write_wins"],
                    default_value="unique_key_upsert",
                ).model_dump()
            )
            if not pks:
                questions.append(
                    ClarificationQuestion(
                        field="primary_keys",
                        question="请确认目标宽表合并去重主键字段名：",
                        options=pk_candidates or ["order_id"],
                        default_value=(pk_candidates[0] if pk_candidates else "order_id"),
                    ).model_dump()
                )

        if sync_mode == SyncMode.INCREMENTAL.value and (
            not intent.get("watermark_column") or "watermark_column" in missing_set
        ):
            questions.append(
                ClarificationQuestion(
                    field="watermark_column",
                    question="增量同步需要指定源端增量水位线时间戳字段：",
                    options=[default_wm] if default_wm else ["updated_at"],
                    default_value=default_wm or "updated_at",
                ).model_dump()
            )

        pii_policy = str(intent.get("pii_policy") or "unspecified")
        if pii_cols and (
            pii_policy in ("unspecified", "none", "")
            or "pii_policy" in missing_set
        ):
            col_names = [c["column"] for c in pii_cols]
            questions.append(
                ClarificationQuestion(
                    field="pii_policy",
                    question=f"源表包含 L3/L4 高敏 PII 字段 {col_names}，请确认脱敏处置策略：",
                    options=["mask", "hash_sha256", "drop"],
                    default_value="mask",
                ).model_dump()
            )

        return {
            "intent_draft": intent,
            "clarification_questions": questions,
            "repair_attempts": 0,
            "max_repair_attempts": int(state.get("max_repair_attempts", 2)),
            "repair_history": [],
            "status": "parsed",
        }

    async def _clarify_if_needed(self, state: EtlGraphState) -> dict[str, Any]:
        questions = state.get("clarification_questions") or []
        if not questions:
            return {}
        answers = interrupt(
            {
                "reason": "missing_required_parameters",
                "questions": questions,
            }
        )
        ans_dict = dict(answers) if isinstance(answers, dict) else {"raw": answers}
        merged_intent = dict(state.get("intent_draft") or {})
        merged_intent.update(ans_dict)
        return {
            "intent_draft": merged_intent,
            "clarification_answers": ans_dict,
            "clarification_questions": [],
            "status": "clarified",
        }

    async def _generate_plan(self, state: EtlGraphState) -> dict[str, Any]:
        sys_msg = SystemMessage(
            content=(
                "你是 SeaTunnel ETL 方案生成器。基于用户需求、已澄清参数和元数据 Profile，"
                "生成完整 EtlPlan JSON（仅输出合法 JSON，不要额外文本）。\n"
                "必须包含字段: name, description, source_tables, target_table, shadow_table, "
                "sync_mode(incremental/full/cdc), write_mode(shadow_swap/upsert/append), "
                "primary_keys, dedup_strategy(unique_key_upsert/last_write_wins), watermark_column, "
                "join_sql(单条只读 SELECT), field_mappings(list of {source_table, source_column, target_column, transform_expr, source_type, target_type, sensitivity_level(L1_PUBLIC|L2_INTERNAL|L3_CONFIDENTIAL|L4_RESTRICTED), masking_rule}), "
                "quality_contract({error_table, max_reject_ratio, rules: [{rule_id, column, rule_type, expression, error_code, action}]}), "
                "supervision_contract({max_read_rows, max_write_bytes, max_duration_seconds, max_output_amplification, max_reject_ratio})。"
            )
        )
        human_msg = HumanMessage(
            content=(
                f"流水线名称: {state['pipeline_name']}\n"
                f"用户需求: {state['user_prompt']}\n"
                f"已澄清意图: {state.get('intent_draft', {})}\n"
                f"澄清答案: {state.get('clarification_answers', {})}\n"
                f"源表 Profiles: {state.get('source_profiles_meta', [])}\n"
                f"目标表 Profile: {state.get('target_profile_meta')}\n"
                f"调度 Cron: {state.get('schedule_cron', '0 */1 * * *')}"
            )
        )
        resp = await self._llm.ainvoke([sys_msg, human_msg])
        raw_plan = extract_json_object(resp.content)
        normalized = _normalize_plan_dict(raw_plan, state)
        plan = EtlPlan.model_validate(normalized)
        nodes, edges = build_dag(plan)
        plan = plan.model_copy(
            update={
                "dag_nodes": nodes,
                "dag_edges": edges,
                "max_sensitivity_level": compute_max_sensitivity(plan),
            }
        )
        hocon = SeaTunnelHoconCompiler.compile(
            plan,
            _conn_from_meta(state["source_conn_meta"]),
            _conn_from_meta(state["target_conn_meta"]),
        )
        return {
            "etl_plan_dict": plan.model_dump(mode="json"),
            "hocon_config": hocon,
            "status": "generated",
        }

    async def _run_gate(self, state: EtlGraphState) -> dict[str, Any]:
        plan = EtlPlan.model_validate(state["etl_plan_dict"])
        hocon = state["hocon_config"]
        src_profiles = _profiles_from_meta(state.get("source_profiles_meta", []))
        tgt_meta = state.get("target_profile_meta")
        tgt_profile = _profiles_from_meta([tgt_meta])[0] if tgt_meta else None

        report: GateReport = DeterministicGate.validate(
            plan,
            hocon,
            source_profiles=src_profiles,
            target_profile=tgt_profile,
            source_type=str(state["source_conn_meta"]["source_type"]),
        )
        return {
            "gate_report_dict": report.model_dump(mode="json"),
            "status": "ready_to_freeze" if report.passed else "gate_failed",
            "assistant_summary": (
                "方案生成并通过全部确定性静态门禁校验，可冻结为不可变版本。"
                if report.passed
                else "方案未通过确定性门禁校验，请查看门禁报告明细。"
            ),
        }

    async def _repair_plan(self, state: EtlGraphState) -> dict[str, Any]:
        attempt = int(state.get("repair_attempts", 0)) + 1
        report_dict = state.get("gate_report_dict") or {}
        failed_items = [c for c in report_dict.get("checks", []) if not c.get("passed")]

        sys_msg = SystemMessage(
            content=(
                "你是 ETL 门禁自动修复器。请根据确定性门禁失败项，最小化修改当前 EtlPlan 并输出完整修复后的 JSON。"
            )
        )
        human_msg = HumanMessage(
            content=(
                f"当前 EtlPlan: {state['etl_plan_dict']}\n"
                f"门禁失败项: {failed_items}\n"
                f"源表 Profiles: {state.get('source_profiles_meta', [])}\n"
                f"目标表 Profile: {state.get('target_profile_meta')}"
            )
        )
        resp = await self._llm.ainvoke([sys_msg, human_msg])
        repaired_raw = extract_json_object(resp.content)
        normalized = _normalize_plan_dict(repaired_raw, state)

        # 对 auto_fixable 问题执行安全确定性兜底修复（仅限主键去重、PII 掩码与影子表后缀）
        if normalized.get("primary_keys") and normalized.get("dedup_strategy") in (
            None,
            "none",
        ):
            normalized["dedup_strategy"] = DedupStrategy.UNIQUE_KEY_UPSERT.value
        for fm in normalized.get("field_mappings", []):
            lvl = str(fm.get("sensitivity_level", ""))
            if (
                lvl in (SensitivityLevel.L3_CONFIDENTIAL.value, SensitivityLevel.L4_RESTRICTED.value)
                and not fm.get("masking_rule")
                and not fm.get("transform_expr")
            ):
                fm["masking_rule"] = "mask"
                fm["transform_expr"] = f"CONCAT(LEFT({fm['source_column']}, 3), '****')"

        plan = EtlPlan.model_validate(normalized)
        nodes, edges = build_dag(plan)
        plan = plan.model_copy(
            update={
                "dag_nodes": nodes,
                "dag_edges": edges,
                "max_sensitivity_level": compute_max_sensitivity(plan),
            }
        )
        hocon = SeaTunnelHoconCompiler.compile(
            plan,
            _conn_from_meta(state["source_conn_meta"]),
            _conn_from_meta(state["target_conn_meta"]),
        )
        history = list(state.get("repair_history") or [])
        history.append(
            {
                "attempt": attempt,
                "failed_rules": [item["rule_code"] for item in failed_items],
            }
        )
        return {
            "etl_plan_dict": plan.model_dump(mode="json"),
            "hocon_config": hocon,
            "repair_attempts": attempt,
            "repair_history": history,
            "status": "repaired",
        }

    async def _dry_run(self, state: EtlGraphState) -> dict[str, Any]:
        plan = EtlPlan.model_validate(state["etl_plan_dict"])
        dry_report = run_plan_dry_run(plan, state.get("source_profiles_meta", []))
        return {
            "dry_run_report_dict": dry_report.model_dump(mode="json"),
            "status": "ready_to_freeze",
            "assistant_summary": (
                f"方案通过全部确定性静态门禁校验，已完成脱敏样本试运行（{dry_report.summary}），可冻结为不可变版本。"
            ),
        }


def run_plan_dry_run(
    plan: EtlPlan,
    source_profiles_meta: list[dict[str, Any]],
) -> DryRunReport:
    """使用脱敏采样快照在内存中执行无副作用试运行校验。"""
    sample_lists = [
        list(prof.get("masked_samples_json") or [])
        for prof in source_profiles_meta
        if prof.get("masked_samples_json")
    ]
    if not sample_lists:
        return DryRunReport(
            executed=True,
            sample_rows_checked=0,
            valid_rows=0,
            rejected_rows=0,
            reject_ratio=0.0,
            summary="无可用探查样本，跳过数据级试运行",
        )

    merged_rows: list[dict[str, Any]] = []
    if len(sample_lists) == 1:
        merged_rows = [dict(r) for r in sample_lists[0][:20]]
    else:
        max_len = min(20, max(len(lst) for lst in sample_lists))
        for idx in range(max_len):
            row: dict[str, Any] = {}
            for lst in sample_lists:
                if lst:
                    row.update(lst[idx % len(lst)])
            merged_rows.append(row)

    valid_rows, rejected_rows, q_rep = QualityEvaluator.evaluate_rows(
        merged_rows, plan, run_id=0
    )
    sup_res = RuntimeSupervisor.evaluate(
        plan,
        read_rows=len(merged_rows),
        valid_rows=len(valid_rows),
        rejected_rows=len(rejected_rows),
        written_bytes=len(str(valid_rows).encode("utf-8")),
        duration_seconds=0.01,
    )
    warnings = [w.message for w in sup_res.warnings] + [
        v.message for v in sup_res.violations
    ]
    summary = (
        f"抽检 {len(merged_rows)} 行：有效 {len(valid_rows)} 行，拦截 {len(rejected_rows)} 行"
        f"（拒绝率 {q_rep.reject_ratio:.1%}）"
    )
    return DryRunReport(
        executed=True,
        sample_rows_checked=len(merged_rows),
        valid_rows=len(valid_rows),
        rejected_rows=len(rejected_rows),
        reject_ratio=q_rep.reject_ratio,
        error_code_counts=q_rep.error_code_counts,
        preview_rows=valid_rows[:5],
        sample_rejected=q_rep.sample_rejected_records[:5],
        warnings=warnings,
        summary=summary,
    )
