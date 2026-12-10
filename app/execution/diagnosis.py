"""硬中断与执行异常的可解释根因诊断器。"""

from typing import Any

from pydantic import BaseModel

from app.execution.quality import QualityReport
from app.execution.supervision import SupervisionResult
from app.studio.contracts import EtlPlan


class DiagnosisReport(BaseModel):
    """结构化可解释根因诊断报告与修复建议。"""

    summary: str
    root_cause_category: str
    violated_rules: list[str]
    error_code_breakdown: dict[str, int]
    sample_evidence: list[dict[str, Any]]
    remediation_steps: list[str]


class RootCauseDiagnoser:
    """结合 QualityReport 与 SupervisionResult 生成可操作根因说明。"""

    @classmethod
    def diagnose(
        cls,
        *,
        plan: EtlPlan,
        quality_report: QualityReport | None,
        supervision_result: SupervisionResult | None,
        exception_detail: str | None = None,
    ) -> DiagnosisReport:
        if exception_detail:
            return DiagnosisReport(
                summary=f"数据面任务执行发生异常中断: {exception_detail}",
                root_cause_category="ENGINE_RUNTIME_ERROR",
                violated_rules=["EXECUTION_RUNTIME_EXCEPTION"],
                error_code_breakdown=(
                    quality_report.error_code_counts if quality_report else {}
                ),
                sample_evidence=(
                    quality_report.sample_rejected_records if quality_report else []
                ),
                remediation_steps=[
                    "检查源库/目标库连通性、表结构及 SeaTunnel 集群负载状态",
                    f"确认正式表 {plan.target_table} 未受污染后，触发受管回滚清理临时影子表",
                ],
            )

        violated = [
            v.rule_code
            for v in (supervision_result.violations if supervision_result else [])
        ]

        if "SUPERVISION_MAX_REJECT_RATIO" in violated and quality_report is not None:
            top_codes = sorted(
                quality_report.error_code_counts.items(),
                key=lambda kv: kv[1],
                reverse=True,
            )
            code_desc = ", ".join(f"{k}({v}行)" for k, v in top_codes) or "未知错误码"
            return DiagnosisReport(
                summary=(
                    f"源端脏数据错误分流率达到 {quality_report.reject_ratio:.1%} "
                    f"（拒绝 {quality_report.rejected_rows}/{quality_report.total_read_rows} 行），"
                    f"超过契约阈值；主要违规类型为：{code_desc}。"
                    f"影子表 {plan.shadow_table} 已拦截发布，正式表 {plan.target_table} 保持洁净。"
                ),
                root_cause_category="DATA_QUALITY_BREACH",
                violated_rules=violated,
                error_code_breakdown=quality_report.error_code_counts,
                sample_evidence=quality_report.sample_rejected_records,
                remediation_steps=[
                    f"排查错误分流表 {quality_report.error_table} 中的异常样本与字段类型解析异常",
                    "与上游确认源表格式变更原因，在 Pipeline Studio 中补充清洗/容错规则",
                    f"立即调用受管回滚接口清理未发布的影子表 {plan.shadow_table} 并释放资源",
                ],
            )

        messages = "; ".join(
            v.message for v in (supervision_result.violations if supervision_result else [])
        )
        return DiagnosisReport(
            summary=f"运行时监督契约触发硬中断：{messages or '预算超限'}",
            root_cause_category="RESOURCE_BUDGET_BREACH",
            violated_rules=violated,
            error_code_breakdown=(
                quality_report.error_code_counts if quality_report else {}
            ),
            sample_evidence=(
                quality_report.sample_rejected_records if quality_report else []
            ),
            remediation_steps=[
                "核查增量水位线过滤条件与多表 JOIN 关联键是否出现笛卡尔积放大",
                f"执行受管回滚清理未发布影子表 {plan.shadow_table} 后，调整监督预算或拆批重试",
            ],
        )
