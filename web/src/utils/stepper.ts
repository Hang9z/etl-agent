import type { DesignSession, ExecutionRun, Preparation } from "../api/client";
import type { StepNode } from "../components/ui/PipelineStepper.vue";

export function buildStepsFromSession(session: DesignSession | null): StepNode[] {
  if (!session) {
    return [
      { key: "gen", label: "生成", state: "active" },
      { key: "gate", label: "门禁", state: "pending" },
      { key: "dry", label: "试运行", state: "pending" },
      { key: "freeze", label: "冻结", state: "pending" },
      { key: "approve", label: "审批", state: "pending" },
      { key: "exec", label: "执行", state: "pending" },
      { key: "publish", label: "发布", state: "pending" },
    ];
  }

  const isInterrupted = session.status === "interrupted";
  const gatePassed = Boolean(session.gate_report?.passed);
  const gateFailed = session.status === "gate_failed" || (session.gate_report && !gatePassed);
  const dryExecuted = Boolean(session.dry_run_report?.executed);
  const isFrozen = session.status === "frozen";

  return [
    {
      key: "gen",
      label: "生成",
      state: isInterrupted ? "active" : session.current_plan ? "done" : "active",
      hint: isInterrupted ? "等待参数澄清恢复" : "LangGraph 编排完成",
    },
    {
      key: "gate",
      label: "门禁",
      state: gateFailed ? "blocked" : gatePassed ? "done" : isInterrupted ? "pending" : "active",
      hint: gatePassed ? "8/8 确定性门禁通过" : gateFailed ? "存在阻断项" : "待校验",
    },
    {
      key: "dry",
      label: "试运行",
      state: dryExecuted ? "done" : gatePassed ? "active" : "pending",
      hint: session.dry_run_report?.summary || "零副作用脱敏试运行",
    },
    {
      key: "freeze",
      label: "冻结",
      state: isFrozen ? "done" : gatePassed ? "active" : "pending",
      hint: isFrozen ? "已锁定 SHA256 版本" : "待冻结为不可变版本",
    },
    {
      key: "approve",
      label: "审批",
      state: isFrozen ? "active" : "pending",
    },
    { key: "exec", label: "执行", state: "pending" },
    { key: "publish", label: "发布", state: "pending" },
  ];
}

export function buildStepsFromPrep(prep: Preparation): StepNode[] {
  const blocked = prep.status === "rejected" || prep.status === "expired" || prep.policy_decision === "deny";
  const approved = prep.status === "approved" || prep.status === "committed";
  const committed = prep.status === "committed";

  return [
    { key: "gen", label: "生成", state: "done" },
    { key: "gate", label: "门禁", state: "done" },
    { key: "dry", label: "试运行", state: "done" },
    { key: "freeze", label: "冻结", state: "done" },
    {
      key: "approve",
      label: "审批",
      state: blocked ? "blocked" : approved ? "done" : "active",
    },
    {
      key: "exec",
      label: "执行",
      state: committed ? "active" : "pending",
    },
    { key: "publish", label: "发布", state: "pending" },
  ];
}

export function buildStepsFromRun(run: ExecutionRun, atomicSwapCompleted = false): StepNode[] {
  const isRunning = run.status === "running" || run.status === "queued";
  const isFailed = run.status === "aborted" || run.status === "failed";
  const isRolledBack = run.status === "rolled_back";
  const isSucceeded = run.status === "succeeded";

  return [
    { key: "gen", label: "生成", state: "done" },
    { key: "gate", label: "门禁", state: "done" },
    { key: "dry", label: "试运行", state: "done" },
    { key: "freeze", label: "冻结", state: "done" },
    { key: "approve", label: "审批", state: "done" },
    {
      key: "exec",
      label: "执行",
      state: isFailed ? "blocked" : isRunning ? "active" : "done",
    },
    {
      key: "publish",
      label: isRolledBack ? "已回滚" : "发布",
      state: isRolledBack
        ? "blocked"
        : isSucceeded && atomicSwapCompleted
        ? "done"
        : isSucceeded
        ? "done"
        : isFailed
        ? "blocked"
        : "pending",
    },
  ];
}
