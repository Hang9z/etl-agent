"""Pipeline Studio 业务编排服务：LangGraph 会话管理、确定性门禁校验、不可变版本冻结与 Diff。"""

import difflib
import re
from typing import Any
from uuid import uuid4

from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.models import DataConnection, MetadataProfile, SensitivityLevel
from app.assets.repositories import AssetsRepository
from app.iam.errors import ConflictError, NotFoundError
from app.shared.clients.lm_provider import LMProviderManager
from app.studio.compiler import (
    SeaTunnelHoconCompiler,
    build_dag,
    build_field_diff,
    compute_artifact_sha256,
    compute_max_sensitivity,
)
from app.studio.contracts import EtlPlan, FieldDiffItem, GateReport
from app.studio.errors import (
    GateValidationError,
    SessionStateError,
)
from app.studio.graph import EtlStudioGraph, extract_interrupt_payload, run_plan_dry_run
from app.studio.models import (
    DesignMessage,
    DesignSession,
    DesignSessionStatus,
    Pipeline,
    PipelineStatus,
    PipelineVersion,
)
from app.studio.repositories import StudioRepository
from app.studio.schemas import (
    DesignMessageOut,
    DesignSessionCreate,
    DesignSessionOut,
    DesignSessionResume,
    DesignSessionValidateRequest,
    FreezeVersionRequest,
    PipelineOut,
    PipelineVersionOut,
    VersionDiffOut,
)


def _slugify_code(raw_name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw_name.strip().lower()).strip("-")
    return (cleaned or f"pipeline-{uuid4().hex[:8]}")[:64]


def _serialize_conn_meta(conn: DataConnection) -> dict[str, Any]:
    return {
        "id": conn.id,
        "name": conn.name,
        "source_type": conn.source_type,
        "config_json": dict(conn.config_json or {}),
        "secret_ref": conn.secret_ref,
    }


def _serialize_profile_meta(prof: MetadataProfile) -> dict[str, Any]:
    return {
        "id": prof.id,
        "project_id": prof.project_id,
        "connection_id": prof.connection_id,
        "asset_name": prof.asset_name,
        "schema_json": list(prof.schema_json or []),
        "approx_row_count": prof.approx_row_count,
        "masked_samples_json": list(prof.masked_samples_json or []),
    }


def _to_session_out(
    ds: DesignSession,
    messages: list[DesignMessage],
) -> DesignSessionOut:
    gate_report = (
        GateReport.model_validate(ds.gate_report_json)
        if ds.gate_report_json
        else None
    )
    field_diff = [FieldDiffItem.model_validate(item) for item in (ds.field_diff_json or [])]
    return DesignSessionOut(
        id=ds.id,
        project_id=ds.project_id,
        pipeline_id=ds.pipeline_id,
        thread_id=ds.thread_id,
        status=ds.status,
        user_prompt=ds.user_prompt,
        source_connection_id=ds.source_connection_id,
        target_connection_id=ds.target_connection_id,
        source_profile_ids=list(ds.source_profile_ids_json or []),
        target_profile_id=ds.target_profile_id,
        pending_interrupt=ds.pending_interrupt_json,
        current_plan=ds.current_plan_json,
        current_hocon=ds.current_hocon,
        gate_report=gate_report,
        dry_run_report=ds.dry_run_report_json,
        field_diff=field_diff,
        repair_history=list(ds.repair_history_json or []),
        messages=[DesignMessageOut.model_validate(m) for m in messages],
        created_by=ds.created_by,
        created_at=ds.created_at,
        updated_at=ds.updated_at,
    )


def _to_version_out(ver: PipelineVersion) -> PipelineVersionOut:
    dag = ver.dag_json or {}
    return PipelineVersionOut(
        id=ver.id,
        project_id=ver.project_id,
        pipeline_id=ver.pipeline_id,
        session_id=ver.session_id,
        version_no=ver.version_no,
        artifact_sha256=ver.artifact_sha256,
        etl_plan=ver.etl_plan_json,
        hocon_config=ver.hocon_config,
        quality_contract=ver.quality_contract_json,
        supervision_contract=ver.supervision_contract_json,
        gate_report=ver.gate_report_json,
        field_diff=list(ver.field_diff_json or []),
        dag_nodes=dag.get("nodes", []),
        dag_edges=dag.get("edges", []),
        schedule_cron=ver.schedule_cron,
        max_sensitivity_level=SensitivityLevel(ver.max_sensitivity_level),
        is_frozen=ver.is_frozen,
        frozen_by=ver.frozen_by,
        frozen_at=ver.frozen_at,
    )


class StudioService:
    """Pipeline Studio 设计编排、门禁与版本控制服务。"""

    def __init__(
        self,
        session: AsyncSession,
        lm_provider: LMProviderManager,
        checkpointer: Any,
    ) -> None:
        self._session = session
        self._assets = AssetsRepository(session)
        self._repo = StudioRepository(session)
        self._lm_provider = lm_provider
        self._checkpointer = checkpointer

    async def _load_context_entities(
        self,
        project_id: int,
        *,
        source_connection_id: int,
        target_connection_id: int,
        source_profile_ids: list[int],
        target_profile_id: int | None,
    ) -> tuple[
        DataConnection,
        DataConnection,
        list[MetadataProfile],
        MetadataProfile | None,
    ]:
        src_conn = await self._assets.get_connection(project_id, source_connection_id)
        if src_conn is None:
            raise NotFoundError(detail=f"源数据源连接不存在: {source_connection_id}")
        tgt_conn = await self._assets.get_connection(project_id, target_connection_id)
        if tgt_conn is None:
            raise NotFoundError(detail=f"目标数据源连接不存在: {target_connection_id}")

        src_profiles: list[MetadataProfile] = []
        for pid in source_profile_ids:
            prof = await self._assets.get_profile(project_id, pid)
            if prof is None:
                raise NotFoundError(detail=f"源端元数据 Profile 不存在: {pid}")
            src_profiles.append(prof)

        tgt_profile: MetadataProfile | None = None
        if target_profile_id is not None:
            tgt_profile = await self._assets.get_profile(project_id, target_profile_id)
            if tgt_profile is None:
                raise NotFoundError(detail=f"目标端元数据 Profile 不存在: {target_profile_id}")

        return src_conn, tgt_conn, src_profiles, tgt_profile

    async def start_session(
        self,
        project_id: int,
        payload: DesignSessionCreate,
        *,
        user_id: int,
    ) -> DesignSessionOut:
        src_conn, tgt_conn, src_profiles, tgt_profile = await self._load_context_entities(
            project_id,
            source_connection_id=payload.source_connection_id,
            target_connection_id=payload.target_connection_id,
            source_profile_ids=payload.source_profile_ids,
            target_profile_id=payload.target_profile_id,
        )
        if payload.pipeline_id is not None:
            existing_pipe = await self._repo.get_pipeline(project_id, payload.pipeline_id)
            if existing_pipe is None:
                raise NotFoundError(detail=f"Pipeline 不存在: {payload.pipeline_id}")

        thread_id = f"proj-{project_id}-{uuid4().hex}"
        ds = DesignSession(
            project_id=project_id,
            pipeline_id=payload.pipeline_id,
            thread_id=thread_id,
            status=DesignSessionStatus.RUNNING.value,
            user_prompt=payload.user_prompt,
            source_connection_id=payload.source_connection_id,
            target_connection_id=payload.target_connection_id,
            source_profile_ids_json=list(payload.source_profile_ids),
            target_profile_id=payload.target_profile_id,
            created_by=user_id,
        )
        await self._repo.create_design_session(ds)
        await self._repo.add_message(
            DesignMessage(
                session_id=ds.id,
                role="user",
                content=payload.user_prompt,
                payload_json={"pipeline_name": payload.pipeline_name},
            )
        )

        graph = EtlStudioGraph(self._lm_provider.get_chat_model(), self._checkpointer)
        initial_state = {
            "user_prompt": payload.user_prompt,
            "pipeline_name": payload.pipeline_name,
            "source_conn_id": src_conn.id,
            "target_conn_id": tgt_conn.id,
            "source_conn_meta": _serialize_conn_meta(src_conn),
            "target_conn_meta": _serialize_conn_meta(tgt_conn),
            "source_profiles_meta": [_serialize_profile_meta(p) for p in src_profiles],
            "target_profile_meta": (
                _serialize_profile_meta(tgt_profile) if tgt_profile else None
            ),
            "schedule_cron": payload.schedule_cron,
        }
        result = await graph.app.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": thread_id}},
        )

        # Avoid setting non-existent attribute in _apply_graph_output
        await self._sync_session_from_graph(ds, result, src_profiles, tgt_profile)
        await self._session.commit()
        messages = await self._repo.list_messages(ds.id)
        return _to_session_out(ds, messages)

    async def _sync_session_from_graph(
        self,
        ds: DesignSession,
        result: dict[str, Any],
        src_profiles: list[MetadataProfile],
        tgt_profile: MetadataProfile | None,
    ) -> None:
        interrupt_payload = extract_interrupt_payload(result)
        if interrupt_payload is not None:
            ds.status = DesignSessionStatus.INTERRUPTED.value
            ds.pending_interrupt_json = interrupt_payload
            questions = interrupt_payload.get("questions", [])
            q_text = "\n".join(
                f"- {q.get('question', q.get('field', '参数确认'))}"
                for q in questions
            )
            await self._repo.add_message(
                DesignMessage(
                    session_id=ds.id,
                    role="assistant",
                    content=f"需要澄清以下参数后继续生成 ETL 方案：\n{q_text}",
                    payload_json=interrupt_payload,
                )
            )
            return

        ds.pending_interrupt_json = None
        plan_dict = result.get("etl_plan_dict")
        hocon = result.get("hocon_config")
        gate_dict = result.get("gate_report_dict")
        ds.current_plan_json = plan_dict
        ds.current_hocon = hocon
        ds.gate_report_json = gate_dict
        ds.dry_run_report_json = result.get("dry_run_report_dict")
        ds.repair_history_json = list(result.get("repair_history") or [])

        if plan_dict:
            plan = EtlPlan.model_validate(plan_dict)
            diffs = build_field_diff(plan, src_profiles, tgt_profile)
            ds.field_diff_json = [item.model_dump(mode="json") for item in diffs]

        passed = bool((gate_dict or {}).get("passed"))
        ds.status = (
            DesignSessionStatus.READY_TO_FREEZE.value
            if passed
            else DesignSessionStatus.GATE_FAILED.value
        )
        await self._repo.add_message(
            DesignMessage(
                session_id=ds.id,
                role="assistant",
                content=str(
                    result.get("assistant_summary")
                    or ("门禁校验通过" if passed else "门禁校验失败")
                ),
                payload_json={"gate_report": gate_dict},
            )
        )

    async def list_sessions(self, project_id: int) -> list[DesignSessionOut]:
        sessions = await self._repo.list_design_sessions(project_id)
        out: list[DesignSessionOut] = []
        for ds in sessions:
            msgs = await self._repo.list_messages(ds.id)
            out.append(_to_session_out(ds, msgs))
        return out

    async def get_session(self, project_id: int, session_id: int) -> DesignSessionOut:
        ds = await self._repo.get_design_session(project_id, session_id)
        if ds is None:
            raise NotFoundError(detail=f"设计会话不存在: {session_id}")
        msgs = await self._repo.list_messages(ds.id)
        return _to_session_out(ds, msgs)

    async def resume_session(
        self,
        project_id: int,
        session_id: int,
        payload: DesignSessionResume,
    ) -> DesignSessionOut:
        ds = await self._repo.get_design_session(project_id, session_id)
        if ds is None:
            raise NotFoundError(detail=f"设计会话不存在: {session_id}")
        if ds.status != DesignSessionStatus.INTERRUPTED.value:
            raise SessionStateError(
                detail=f"当前会话状态为 {ds.status}，仅 interrupted 状态支持恢复"
            )

        _, _, src_profiles, tgt_profile = await self._load_context_entities(
            project_id,
            source_connection_id=ds.source_connection_id,
            target_connection_id=ds.target_connection_id,
            source_profile_ids=list(ds.source_profile_ids_json or []),
            target_profile_id=ds.target_profile_id,
        )

        await self._repo.add_message(
            DesignMessage(
                session_id=ds.id,
                role="user",
                content="已确认澄清参数",
                payload_json={"answers": payload.answers},
            )
        )

        graph = EtlStudioGraph(self._lm_provider.get_chat_model(), self._checkpointer)
        result = await graph.app.ainvoke(
            Command(resume=payload.answers),
            config={"configurable": {"thread_id": ds.thread_id}},
        )
        await self._sync_session_from_graph(ds, result, src_profiles, tgt_profile)
        await self._session.commit()
        msgs = await self._repo.list_messages(ds.id)
        return _to_session_out(ds, msgs)

    async def validate_session(
        self,
        project_id: int,
        session_id: int,
        payload: DesignSessionValidateRequest,
    ) -> DesignSessionOut:
        ds = await self._repo.get_design_session(project_id, session_id)
        if ds is None:
            raise NotFoundError(detail=f"设计会话不存在: {session_id}")

        src_conn, tgt_conn, src_profiles, tgt_profile = await self._load_context_entities(
            project_id,
            source_connection_id=ds.source_connection_id,
            target_connection_id=ds.target_connection_id,
            source_profile_ids=list(ds.source_profile_ids_json or []),
            target_profile_id=ds.target_profile_id,
        )

        if payload.etl_plan is not None:
            plan = payload.etl_plan
            nodes, edges = build_dag(plan)
            plan = plan.model_copy(
                update={
                    "dag_nodes": nodes,
                    "dag_edges": edges,
                    "max_sensitivity_level": compute_max_sensitivity(plan),
                }
            )
        elif ds.current_plan_json is not None:
            plan = EtlPlan.model_validate(ds.current_plan_json)
        else:
            raise SessionStateError(detail="会话尚未生成 EtlPlan，无法执行门禁校验")

        hocon = (
            payload.hocon_config
            if payload.hocon_config is not None
            else SeaTunnelHoconCompiler.compile(plan, src_conn, tgt_conn)
        )

        from app.studio.gate import DeterministicGate

        report = DeterministicGate.validate(
            plan,
            hocon,
            source_profiles=src_profiles,
            target_profile=tgt_profile,
            source_type=src_conn.source_type,
        )
        diffs = build_field_diff(plan, src_profiles, tgt_profile)

        ds.current_plan_json = plan.model_dump(mode="json")
        ds.current_hocon = hocon
        ds.gate_report_json = report.model_dump(mode="json")
        ds.field_diff_json = [item.model_dump(mode="json") for item in diffs]

        if not report.passed:
            ds.status = DesignSessionStatus.GATE_FAILED.value
            ds.dry_run_report_json = None
            failed_msgs = [c.message for c in report.checks if not c.passed]
            raise GateValidationError(
                detail="确定性门禁校验未通过: " + " | ".join(failed_msgs),
                extensions={"gate_report": report.model_dump(mode="json")},
            )

        ds.dry_run_report_json = run_plan_dry_run(
            plan, [_serialize_profile_meta(p) for p in src_profiles]
        ).model_dump(mode="json")
        ds.status = DesignSessionStatus.READY_TO_FREEZE.value
        await self._session.commit()
        msgs = await self._repo.list_messages(ds.id)
        return _to_session_out(ds, msgs)

    async def freeze_version(
        self,
        project_id: int,
        session_id: int,
        payload: FreezeVersionRequest,
        *,
        user_id: int,
    ) -> PipelineVersionOut:
        ds = await self._repo.get_design_session(project_id, session_id)
        if ds is None:
            raise NotFoundError(detail=f"设计会话不存在: {session_id}")
        if ds.current_plan_json is None or ds.current_hocon is None:
            raise SessionStateError(detail="会话尚未生成有效 EtlPlan/HOCON，无法冻结版本")

        src_conn, _, src_profiles, tgt_profile = await self._load_context_entities(
            project_id,
            source_connection_id=ds.source_connection_id,
            target_connection_id=ds.target_connection_id,
            source_profile_ids=list(ds.source_profile_ids_json or []),
            target_profile_id=ds.target_profile_id,
        )
        plan = EtlPlan.model_validate(ds.current_plan_json)
        if payload.schedule_cron:
            plan = plan.model_copy(update={"schedule_cron": payload.schedule_cron})
        hocon = ds.current_hocon

        # 冻结前强制服务端二次独立重跑确定性门禁，严禁绕过
        from app.studio.gate import DeterministicGate

        report = DeterministicGate.validate(
            plan,
            hocon,
            source_profiles=src_profiles,
            target_profile=tgt_profile,
            source_type=src_conn.source_type,
        )
        if not report.passed:
            failed_msgs = [c.message for c in report.checks if not c.passed]
            raise GateValidationError(
                detail="制品未通过确定性门禁，拒绝冻结不可变版本: "
                + " | ".join(failed_msgs),
                extensions={"gate_report": report.model_dump(mode="json")},
            )

        pipeline: Pipeline | None = None
        if ds.pipeline_id is not None:
            pipeline = await self._repo.get_pipeline(project_id, ds.pipeline_id)
        if pipeline is None:
            code = payload.pipeline_code or _slugify_code(plan.name)
            existing = await self._repo.get_pipeline_by_code(project_id, code)
            if existing is not None:
                if payload.pipeline_code:
                    raise ConflictError(detail=f"Pipeline code 已存在: {code}")
                code = f"{code[:55]}-{uuid4().hex[:6]}"
            pipeline = await self._repo.create_pipeline(
                Pipeline(
                    project_id=project_id,
                    code=code,
                    name=payload.pipeline_name or plan.name,
                    description=plan.description,
                    source_connection_id=ds.source_connection_id,
                    target_connection_id=ds.target_connection_id,
                    status=PipelineStatus.ACTIVE.value,
                    latest_version_no=0,
                    created_by=user_id,
                )
            )
            ds.pipeline_id = pipeline.id

        next_version = pipeline.latest_version_no + 1
        pipeline.latest_version_no = next_version
        pipeline.status = PipelineStatus.ACTIVE.value

        nodes, edges = build_dag(plan)
        plan = plan.model_copy(
            update={
                "dag_nodes": nodes,
                "dag_edges": edges,
                "max_sensitivity_level": compute_max_sensitivity(plan),
            }
        )
        diffs = build_field_diff(plan, src_profiles, tgt_profile)
        sha256 = compute_artifact_sha256(plan, hocon)

        version = PipelineVersion(
            project_id=project_id,
            pipeline_id=pipeline.id,
            session_id=ds.id,
            version_no=next_version,
            artifact_sha256=sha256,
            etl_plan_json=plan.model_dump(mode="json"),
            hocon_config=hocon,
            quality_contract_json=plan.quality_contract.model_dump(mode="json"),
            supervision_contract_json=plan.supervision_contract.model_dump(mode="json"),
            gate_report_json=report.model_dump(mode="json"),
            field_diff_json=[d.model_dump(mode="json") for d in diffs],
            dag_json={
                "nodes": [n.model_dump(mode="json") for n in nodes],
                "edges": [e.model_dump(mode="json") for e in edges],
            },
            schedule_cron=plan.schedule_cron,
            max_sensitivity_level=plan.max_sensitivity_level.value,
            is_frozen=True,
            frozen_by=user_id,
        )
        await self._repo.create_version(version)
        ds.status = DesignSessionStatus.FROZEN.value
        ds.gate_report_json = report.model_dump(mode="json")
        await self._session.commit()
        return _to_version_out(version)

    async def list_pipelines(self, project_id: int) -> list[PipelineOut]:
        items = await self._repo.list_pipelines(project_id)
        return [PipelineOut.model_validate(item) for item in items]

    async def get_pipeline(self, project_id: int, pipeline_id: int) -> PipelineOut:
        pipe = await self._repo.get_pipeline(project_id, pipeline_id)
        if pipe is None:
            raise NotFoundError(detail=f"Pipeline 不存在: {pipeline_id}")
        return PipelineOut.model_validate(pipe)

    async def list_versions(
        self, project_id: int, pipeline_id: int
    ) -> list[PipelineVersionOut]:
        pipe = await self._repo.get_pipeline(project_id, pipeline_id)
        if pipe is None:
            raise NotFoundError(detail=f"Pipeline 不存在: {pipeline_id}")
        items = await self._repo.list_versions(project_id, pipeline_id)
        return [_to_version_out(item) for item in items]

    async def get_version(
        self, project_id: int, pipeline_id: int, version_no: int
    ) -> PipelineVersionOut:
        ver = await self._repo.get_version(project_id, pipeline_id, version_no)
        if ver is None:
            raise NotFoundError(
                detail=f"Pipeline {pipeline_id} 的版本 v{version_no} 不存在"
            )
        return _to_version_out(ver)

    async def diff_versions(
        self,
        project_id: int,
        pipeline_id: int,
        from_version_no: int,
        to_version_no: int,
    ) -> VersionDiffOut:
        v_from = await self._repo.get_version(project_id, pipeline_id, from_version_no)
        if v_from is None:
            raise NotFoundError(
                detail=f"Pipeline {pipeline_id} 的版本 v{from_version_no} 不存在"
            )
        v_to = await self._repo.get_version(project_id, pipeline_id, to_version_no)
        if v_to is None:
            raise NotFoundError(
                detail=f"Pipeline {pipeline_id} 的版本 v{to_version_no} 不存在"
            )

        from_map = {
            fm["target_column"]: fm
            for fm in v_from.etl_plan_json.get("field_mappings", [])
        }
        to_map = {
            fm["target_column"]: fm
            for fm in v_to.etl_plan_json.get("field_mappings", [])
        }

        added = sorted(set(to_map.keys()) - set(from_map.keys()))
        removed = sorted(set(from_map.keys()) - set(to_map.keys()))
        changed: list[dict[str, Any]] = []
        for col in sorted(set(from_map.keys()) & set(to_map.keys())):
            if from_map[col] != to_map[col]:
                changed.append(
                    {
                        "target_column": col,
                        "before": from_map[col],
                        "after": to_map[col],
                    }
                )

        hocon_diff = list(
            difflib.unified_diff(
                v_from.hocon_config.splitlines(),
                v_to.hocon_config.splitlines(),
                fromfile=f"v{from_version_no}.hocon",
                tofile=f"v{to_version_no}.hocon",
                lineterm="",
            )
        )

        return VersionDiffOut(
            pipeline_id=pipeline_id,
            from_version_no=from_version_no,
            to_version_no=to_version_no,
            from_sha256=v_from.artifact_sha256,
            to_sha256=v_to.artifact_sha256,
            added_fields=added,
            removed_fields=removed,
            changed_fields=changed,
            quality_contract_changed=(
                v_from.quality_contract_json != v_to.quality_contract_json
            ),
            supervision_contract_changed=(
                v_from.supervision_contract_json != v_to.supervision_contract_json
            ),
            hocon_unified_diff=hocon_diff,
        )
