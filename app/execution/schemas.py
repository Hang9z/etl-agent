"""数据面执行与治理 API 请求/响应模型。"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.harness.schemas import ExecutionRunOut


class DispatchOutboxRequest(BaseModel):
    """Outbox 投递调度模式（inline 同步执行或 celery 异步投递）。"""

    mode: Literal["inline", "celery"] = "inline"


class DispatchOutboxOut(BaseModel):
    """Outbox 投递结果。"""

    dispatched_count: int
    run_ids: list[int]
    mode: str
    runs: list[ExecutionRunOut] = Field(default_factory=list)


class ExecuteRunRequest(BaseModel):
    """触发指定 ExecutionRun 执行。"""

    mode: Literal["inline", "celery"] = "inline"
    capability_token: str | None = None


class CancelRunRequest(BaseModel):
    """手工中止执行实例请求。"""

    reason: str = Field(default="操作员手工触发运行中止", max_length=512)


class RollbackRequest(BaseModel):
    """受管回滚请求。"""

    reason: str = Field(default="操作员发起受管回滚清理", max_length=512)


class RunReportOut(BaseModel):
    """执行详情、质量契约分流与可解释诊断完整报告。"""

    execution_run: ExecutionRunOut
    metrics: dict[str, Any]
    quality_report: dict[str, Any]
    diagnosis: dict[str, Any] | None = None
    rollback_summary: dict[str, Any] | None = None


class SeaTunnelOverviewOut(BaseModel):
    """SeaTunnel Zeta 集群运行概览。"""

    reachable: bool
    rest_url: str
    overview: dict[str, Any] = Field(default_factory=dict)
    running_jobs: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None
