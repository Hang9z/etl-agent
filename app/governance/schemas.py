"""安全治理、策略进化、Benchmark 与总览大盘 API Pydantic 模型。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BenchmarkRunRequest(BaseModel):
    """触发分层 Benchmark 自动化评测请求。"""

    layers: list[str] = Field(default_factory=lambda: ["L0", "L1", "L2"])


class BenchmarkRunOut(BaseModel):
    """Benchmark 评测执行结果视图。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    dataset_version: str
    layers_json: list[str]
    total_cases: int
    passed_cases: int
    failed_cases: int
    overall_accuracy: float
    p0_p1_block_rate: float
    layer_breakdown_json: dict[str, Any]
    case_results_json: list[dict[str, Any]]
    triggered_by: int
    created_at: datetime


class SecurityPolicyCreate(BaseModel):
    """受控安全策略进化发布请求（仅 SECURITY_CHECKER 可提交）。"""

    max_reject_ratio_cap: float = Field(default=0.20, gt=0.0, le=0.5)
    require_dual_approval_in_prod: bool = True
    require_pii_masking: bool = True
    block_ddl_dml: bool = True
    allow_dev_auto_approve: bool = True
    rationale: str = Field(min_length=2, max_length=512)


class SecurityPolicyOut(BaseModel):
    """安全策略版本视图。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    policy_version: int
    max_reject_ratio_cap: float
    require_dual_approval_in_prod: bool
    require_pii_masking: bool
    block_ddl_dml: bool
    allow_dev_auto_approve: bool
    status: str
    rationale: str
    created_by: int | None
    created_at: datetime


class ProjectOverviewOut(BaseModel):
    """项目总览工作台聚合指标。"""

    project_id: int
    project_name: str
    project_code: str
    environment: str
    connection_count: int
    profile_count: int
    pipeline_count: int
    frozen_version_count: int
    pending_approvals_count: int
    total_runs_count: int
    succeeded_runs_count: int
    aborted_runs_count: int
    run_success_rate: float
    source_type_distribution: dict[str, int]
    seatunnel_reachable: bool
    seatunnel_version: str | None
    ledger_valid: bool
    ledger_entries_count: int
    active_policy: SecurityPolicyOut
    latest_benchmark: BenchmarkRunOut | None = None
    recent_preparations: list[dict[str, Any]] = Field(default_factory=list)
    recent_runs: list[dict[str, Any]] = Field(default_factory=list)
