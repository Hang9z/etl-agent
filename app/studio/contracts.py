"""Pipeline Studio 核心契约模型（EtlPlan、质量契约、监督契约、门禁报告与字段 Diff）。"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.assets.models import SensitivityLevel


class SyncMode(StrEnum):
    """数据同步模式。"""

    FULL = "full"
    INCREMENTAL = "incremental"
    CDC = "cdc"


class WriteMode(StrEnum):
    """目标写入与发布模式。"""

    APPEND = "append"
    UPSERT = "upsert"
    SHADOW_SWAP = "shadow_swap"


class DedupStrategy(StrEnum):
    """主键去重策略。"""

    NONE = "none"
    LAST_WRITE_WINS = "last_write_wins"
    UNIQUE_KEY_UPSERT = "unique_key_upsert"


class FieldMapping(BaseModel):
    """源端字段到目标端字段的映射与脱敏规则。"""

    source_table: str = Field(min_length=1)
    source_column: str = Field(min_length=1)
    target_column: str = Field(min_length=1)
    transform_expr: str = ""
    source_type: str = "string"
    target_type: str = "string"
    sensitivity_level: SensitivityLevel = SensitivityLevel.L2_INTERNAL
    masking_rule: str | None = None
    nullable: bool = True


class QualityRule(BaseModel):
    """单条字段级质量契约规则。"""

    rule_id: str = Field(min_length=1)
    column: str = Field(min_length=1)
    rule_type: str = Field(min_length=1)
    expression: str = Field(min_length=1)
    error_code: str = Field(min_length=1)
    action: str = "route_to_error_table"


class QualityContract(BaseModel):
    """数据质量契约与错误分流配置。"""

    error_table: str = Field(min_length=1)
    max_reject_ratio: float = Field(default=0.20, gt=0.0, le=0.5)
    rules: list[QualityRule] = Field(default_factory=list)


class RuntimeSupervisionContract(BaseModel):
    """运行时监督预算契约。"""

    max_read_rows: int = Field(default=1_000_000, gt=0)
    max_write_bytes: int = Field(default=1_073_741_824, gt=0)
    max_duration_seconds: int = Field(default=600, gt=0)
    max_output_amplification: float = Field(default=5.0, gt=0.0)
    max_reject_ratio: float = Field(default=0.20, gt=0.0, le=0.5)


class DagNode(BaseModel):
    """DAG 拓扑节点。"""

    id: str = Field(min_length=1)
    node_type: str = Field(min_length=1)
    label: str = Field(min_length=1)
    table_name: str = ""


class DagEdge(BaseModel):
    """DAG 拓扑有向边。"""

    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    label: str = ""


class EtlPlan(BaseModel):
    """结构化 ETL 执行计划契约。"""

    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    source_connection_id: int = Field(gt=0)
    target_connection_id: int = Field(gt=0)
    source_tables: list[str] = Field(min_length=1)
    target_table: str = Field(min_length=1)
    shadow_table: str = Field(min_length=1)
    sync_mode: SyncMode = SyncMode.INCREMENTAL
    write_mode: WriteMode = WriteMode.SHADOW_SWAP
    primary_keys: list[str] = Field(default_factory=list)
    dedup_strategy: DedupStrategy = DedupStrategy.UNIQUE_KEY_UPSERT
    watermark_column: str | None = None
    join_sql: str = ""
    filter_sql: str = ""
    field_mappings: list[FieldMapping] = Field(min_length=1)
    quality_contract: QualityContract
    supervision_contract: RuntimeSupervisionContract = Field(
        default_factory=RuntimeSupervisionContract
    )
    schedule_cron: str = "0 */1 * * *"
    dag_nodes: list[DagNode] = Field(default_factory=list)
    dag_edges: list[DagEdge] = Field(default_factory=list)
    max_sensitivity_level: SensitivityLevel = SensitivityLevel.L2_INTERNAL


class GateCheckItem(BaseModel):
    """确定性静态门禁单项检查结果。"""

    rule_code: str
    passed: bool
    severity: str = "error"
    message: str
    auto_fixable: bool = False


class GateReport(BaseModel):
    """确定性静态门禁完整报告。"""

    passed: bool
    checks: list[GateCheckItem]
    error_count: int = 0
    warning_count: int = 0


class FieldDiffItem(BaseModel):
    """源表至目标表的字段映射及脱敏前后结构对比。"""

    source_table: str
    source_column: str
    source_type: str
    target_column: str
    target_type: str
    sensitivity_level: SensitivityLevel
    masking_before: str
    masking_after: str
    transform_expr: str


class ClarificationQuestion(BaseModel):
    """LangGraph 中断澄清提问结构。"""

    field: str
    question: str
    options: list[str] = Field(default_factory=list)
    required: bool = True
    default_value: str | None = None


class DryRunReport(BaseModel):
    """LangGraph 门禁通过后的内存脱敏样本试运行报告（零外部副作用）。"""

    executed: bool = True
    sample_rows_checked: int = 0
    valid_rows: int = 0
    rejected_rows: int = 0
    reject_ratio: float = 0.0
    error_code_counts: dict[str, int] = Field(default_factory=dict)
    preview_rows: list[dict[str, Any]] = Field(default_factory=list)
    sample_rejected: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    summary: str = ""
