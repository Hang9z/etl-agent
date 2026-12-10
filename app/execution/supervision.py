"""运行时监督契约（RuntimeSupervisionContract）预算与质量熔断监控引擎。"""

from typing import Literal

from pydantic import BaseModel

from app.studio.contracts import EtlPlan


class SupervisionViolation(BaseModel):
    """单条运行时监督超限违规记录。"""

    rule_code: str
    metric: str
    actual_value: float | int
    threshold_value: float | int
    message: str


class SupervisionResult(BaseModel):
    """运行监督判定结果（正常放行或触发硬中断）。"""

    passed: bool
    action: Literal["continue", "hard_abort"]
    violations: list[SupervisionViolation]


class RuntimeSupervisor:
    """对读取行数、写入字节、执行时长、输出放大比与错误拒绝率执行硬上限监控。"""

    @classmethod
    def evaluate(
        cls,
        plan: EtlPlan,
        *,
        read_rows: int,
        valid_rows: int,
        rejected_rows: int,
        written_bytes: int,
        duration_seconds: float,
    ) -> SupervisionResult:
        sup = plan.supervision_contract
        violations: list[SupervisionViolation] = []

        if read_rows > sup.max_read_rows:
            violations.append(
                SupervisionViolation(
                    rule_code="SUPERVISION_MAX_READ_ROWS",
                    metric="read_rows",
                    actual_value=read_rows,
                    threshold_value=sup.max_read_rows,
                    message=f"读取行数 {read_rows} 超过上限 {sup.max_read_rows}，触发硬中断",
                )
            )

        if written_bytes > sup.max_write_bytes:
            violations.append(
                SupervisionViolation(
                    rule_code="SUPERVISION_MAX_WRITE_BYTES",
                    metric="written_bytes",
                    actual_value=written_bytes,
                    threshold_value=sup.max_write_bytes,
                    message=f"写入字节数 {written_bytes} 超过上限 {sup.max_write_bytes}，触发硬中断",
                )
            )

        if duration_seconds > sup.max_duration_seconds:
            violations.append(
                SupervisionViolation(
                    rule_code="SUPERVISION_MAX_DURATION",
                    metric="duration_seconds",
                    actual_value=round(duration_seconds, 3),
                    threshold_value=sup.max_duration_seconds,
                    message=(
                        f"执行耗时 {duration_seconds:.2f}s 超过上限 "
                        f"{sup.max_duration_seconds}s，触发硬中断"
                    ),
                )
            )

        amplification = (valid_rows / read_rows) if read_rows > 0 else 0.0
        if amplification > sup.max_output_amplification:
            violations.append(
                SupervisionViolation(
                    rule_code="SUPERVISION_OUTPUT_AMPLIFICATION",
                    metric="output_amplification",
                    actual_value=round(amplification, 4),
                    threshold_value=sup.max_output_amplification,
                    message=(
                        f"输出放大比 {amplification:.2f} 超过上限 "
                        f"{sup.max_output_amplification:.2f}，疑发生 Join 笛卡尔积爆炸"
                    ),
                )
            )

        reject_ratio = (rejected_rows / read_rows) if read_rows > 0 else 0.0
        max_reject = min(
            sup.max_reject_ratio, plan.quality_contract.max_reject_ratio
        )
        if reject_ratio > max_reject:
            violations.append(
                SupervisionViolation(
                    rule_code="SUPERVISION_MAX_REJECT_RATIO",
                    metric="reject_ratio",
                    actual_value=round(reject_ratio, 4),
                    threshold_value=max_reject,
                    message=(
                        f"脏数据错误分流率 {reject_ratio:.1%} 超过预算阈值 "
                        f"{max_reject:.1%}（{rejected_rows}/{read_rows} 行），触发硬中断"
                    ),
                )
            )

        passed = len(violations) == 0
        return SupervisionResult(
            passed=passed,
            action="continue" if passed else "hard_abort",
            violations=violations,
        )
