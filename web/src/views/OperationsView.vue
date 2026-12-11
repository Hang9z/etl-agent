<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  KeyRound,
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Square,
  Terminal,
  XCircle,
} from "lucide-vue-next";
import {
  ApiError,
  api,
  type ExecutionRun,
  type OutboxEventItem,
  type UserBrief,
} from "../api/client";
import PipelineStepper from "../components/ui/PipelineStepper.vue";
import UiBadge from "../components/ui/UiBadge.vue";
import UiButton from "../components/ui/UiButton.vue";
import UiCard from "../components/ui/UiCard.vue";
import UiDialog from "../components/ui/UiDialog.vue";
import UiEmpty from "../components/ui/UiEmpty.vue";
import UiField from "../components/ui/UiField.vue";
import UiHash from "../components/ui/UiHash.vue";
import UiInput from "../components/ui/UiInput.vue";
import UiRiskTag from "../components/ui/UiRiskTag.vue";
import UiSensitivityTag from "../components/ui/UiSensitivityTag.vue";
import UiSkeleton from "../components/ui/UiSkeleton.vue";
import UiStatus from "../components/ui/UiStatus.vue";
import UiTable, { type TableColumn } from "../components/ui/UiTable.vue";
import UiTabs, { type TabItem } from "../components/ui/UiTabs.vue";
import UiTime from "../components/ui/UiTime.vue";
import { useAuthStore } from "../stores/auth";
import { useToastStore } from "../stores/toast";
import {
  formatBytes,
  formatDuration,
  formatNumber,
  formatPercent,
} from "../utils/format";
import {
  POLICY_DECISION_MAP,
  POLICY_RULE_MAP,
  ROOT_CAUSE_MAP,
  getEventMeta,
  getRoleMeta,
} from "../utils/labels";
import { buildStepsFromPrep, buildStepsFromRun } from "../utils/stepper";
import { hasRole, type ExtendedPreparation } from "../utils/types";

const auth = useAuthStore();
const toast = useToastStore();
const route = useRoute();

const activeTab = ref<"approvals" | "runs" | "outbox">("approvals");
const preparations = ref<ExtendedPreparation[]>([]);
const runs = ref<ExecutionRun[]>([]);
const outboxEvents = ref<OutboxEventItem[]>([]);
const allUsers = ref<UserBrief[]>([]);

const selectedPrep = ref<ExtendedPreparation | null>(null);
const selectedRunReport = ref<Record<string, any> | null>(null);

const slotComments = ref<Record<string, string>>({});
const dispatchMode = ref<"inline" | "celery">("inline");
const loading = ref(false);
const busy = ref(false);
const loadError = ref("");

const commitDialogPrep = ref<ExtendedPreparation | null>(null);
const rollbackDialogRun = ref<ExecutionRun | null>(null);
const cancelDialogRun = ref<ExecutionRun | null>(null);
const rollbackReason = ref("操作员控制台触发受管回滚");
const logsExpanded = ref(true);
const hoveredBatchIdx = ref<number | null>(null);

const isOperator = computed(() => hasRole(auth.activeRoles, "operator"));

const pendingPrepCount = computed(
  () => preparations.value.filter((p) => p.status === "pending_approval").length
);
const pendingOutboxCount = computed(
  () => outboxEvents.value.filter((e) => e.status === "pending").length
);

const mainTabs = computed<TabItem[]>(() => [
  {
    key: "approvals",
    label: "审批队列",
    badge: pendingPrepCount.value || undefined,
    tone: pendingPrepCount.value > 0 ? "warning" : "neutral",
  },
  {
    key: "runs",
    label: "执行记录",
    badge: runs.value.length || undefined,
  },
  {
    key: "outbox",
    label: "Outbox",
    badge: pendingOutboxCount.value || undefined,
    tone: pendingOutboxCount.value > 0 ? "warning" : "neutral",
  },
]);

const userNameMap = computed(() => {
  const m = new Map<number, string>();
  for (const u of allUsers.value) {
    m.set(u.id, `${u.display_name} (${u.username})`);
  }
  return m;
});

function resolveUser(id: number | null | undefined): string {
  if (!id) return "-";
  return userNameMap.value.get(id) || `User #${id}`;
}

function getSlotComment(prepId: number, slotRole: string): string {
  const key = `${prepId}:${slotRole}`;
  if (!(key in slotComments.value)) {
    slotComments.value[key] = "核对无误，同意放行";
  }
  return slotComments.value[key];
}

function setSlotComment(prepId: number, slotRole: string, val: string) {
  slotComments.value[`${prepId}:${slotRole}`] = val;
}

function slotDisabledReason(prep: ExtendedPreparation, slotRole: string): string {
  if (auth.user?.id === prep.requested_by) {
    return "你是申请人，违反四眼职责分离原则不能自批";
  }
  if (!hasRole(auth.activeRoles, slotRole)) {
    return `需要 ${slotRole} (${getRoleMeta(slotRole).label}) 角色`;
  }
  if (prep.approval_slots.some((s) => s.decided_by === auth.user?.id)) {
    return "同一审批人禁止兼任同一准备单的多个审批槽";
  }
  return "";
}

const kvLabels: Record<string, string> = {
  source_connection_id: "源端连接 ID",
  target_connection_id: "目标端连接 ID",
  source_tables: "源表集合",
  target_table: "目标正式表",
  shadow_table: "隔离影子表",
  error_table: "异常分流表",
  write_mode: "写入模式",
  sync_mode: "同步模式",
  primary_keys: "主键字段",
  mapped_column_count: "映射字段数",
  quality_rule_count: "质量规则数",
  atomic_shadow_swap: "原子 Swap 发布",
  max_read_rows: "最大读取行数",
  max_write_bytes: "最大写入字节",
  max_duration_seconds: "最长运行时间",
  max_output_amplification: "最大输出放大比",
  max_reject_ratio: "最大拒收率阈值",
  strategy: "回滚策略",
};

function formatFactEntries(obj: Record<string, unknown> | undefined) {
  if (!obj) return [];
  return Object.entries(obj).map(([key, raw]) => {
    let val = "-";
    if (Array.isArray(raw)) {
      val = raw.length ? raw.join(", ") : "-";
    } else if (typeof raw === "boolean") {
      val = raw ? "是" : "否";
    } else if (key === "max_write_bytes") {
      val = formatBytes(raw as number);
    } else if (key === "max_duration_seconds") {
      val = formatDuration(raw as number);
    } else if (key === "max_read_rows" || key.endsWith("_count")) {
      val = `${formatNumber(raw as number)}`;
    } else if (key === "max_reject_ratio") {
      val = formatPercent(Number(raw), 1);
    } else if (raw !== null && raw !== undefined) {
      val = String(raw);
    }
    return {
      key,
      label: kvLabels[key] || key,
      value: val,
    };
  });
}

// Run report computed helpers
const activeRun = computed<ExecutionRun | null>(() => {
  const er = selectedRunReport.value?.execution_run;
  if (er) return er as ExecutionRun;
  return runs.value[0] || null;
});

const runSteps = computed(() => {
  if (!activeRun.value) return [];
  const swapped = Boolean(selectedRunReport.value?.metrics?.atomic_swap_completed);
  return buildStepsFromRun(activeRun.value, swapped);
});

const runBanner = computed(() => {
  const run = activeRun.value;
  if (!run) return null;
  const metrics = selectedRunReport.value?.metrics || {};
  const qr = selectedRunReport.value?.quality_report || {};
  const diag = selectedRunReport.value?.diagnosis;
  const rb = selectedRunReport.value?.rollback_summary;

  if (run.status === "succeeded") {
    const target = metrics.target_table || "目标正式表";
    return {
      tone: "success" as const,
      title: "执行成功并完成发布",
      text: metrics.atomic_swap_completed
        ? `已完成影子表原子 Swap 发布到 ${target}，有效写入 ${formatNumber(qr.valid_rows ?? 0)} 行。`
        : `执行完成，有效写入 ${formatNumber(qr.valid_rows ?? 0)} 行。`,
    };
  }
  if (run.status === "aborted" || run.status === "failed") {
    return {
      tone: "danger" as const,
      title: run.status === "aborted" ? "监督熔断硬中断" : "数据面执行失败",
      text:
        diag?.summary ||
        `拒绝率 ${formatPercent(qr.reject_ratio ?? 0, 1)} 或运行指标越限，已阻止发布，正式表未被修改。`,
    };
  }
  if (run.status === "rolled_back") {
    return {
      tone: "neutral" as const,
      title: "已完成受管回滚",
      text: rb ? `${rb.action} — ${rb.reason}` : "已按受管回滚方案完成恢复与存证。",
    };
  }
  return {
    tone: "info" as const,
    title: run.status === "running" ? "正在执行数据面任务" : "等待投递执行",
    text: "已绑定单次 Ed25519 Capability 令牌，等待操作员执行或 Celery 消费。",
  };
});

// Throughput + reject ratio SVG chart
interface ChartPoint {
  batchNo: number;
  throughput: number;
  rejectRatio: number;
  readRows: number;
  validRows: number;
  rejectedRows: number;
  x: number;
  yT: number;
  yR: number;
}

const chartBox = { w: 560, h: 164, padL: 44, padR: 42, padT: 16, padB: 26 };

const chartPoints = computed<ChartPoint[]>(() => {
  const raw = selectedRunReport.value?.metrics?.throughput_series;
  if (!Array.isArray(raw) || raw.length === 0) return [];
  const innerW = chartBox.w - chartBox.padL - chartBox.padR;
  const innerH = chartBox.h - chartBox.padT - chartBox.padB;
  const maxT = Math.max(...raw.map((p) => Number(p.throughput_rows_per_sec || 0)), 1);

  return raw.map((p, i) => {
    const t = Number(p.throughput_rows_per_sec || 0);
    const read = Number(p.read_rows || 0);
    const rej = Number(p.rejected_rows || 0);
    const ratio = read > 0 ? rej / read : 0;
    const x =
      raw.length === 1
        ? chartBox.padL + innerW / 2
        : chartBox.padL + (i / (raw.length - 1)) * innerW;
    const yT = chartBox.padT + innerH - (t / maxT) * innerH;
    const yR = chartBox.padT + innerH - Math.min(1, ratio) * innerH;
    return {
      batchNo: Number(p.batch_no || i + 1),
      throughput: t,
      rejectRatio: ratio,
      readRows: read,
      validRows: Number(p.valid_rows || 0),
      rejectedRows: rej,
      x,
      yT,
      yR,
    };
  });
});

const maxThroughputVal = computed(() => {
  if (!chartPoints.value.length) return 0;
  return Math.max(...chartPoints.value.map((p) => p.throughput));
});

const throughputLinePath = computed(() =>
  chartPoints.value.map((p, idx) => `${idx === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.yT.toFixed(1)}`).join(" ")
);

const throughputAreaPath = computed(() => {
  if (chartPoints.value.length === 0) return "";
  const baseY = chartBox.h - chartBox.padB;
  const first = chartPoints.value[0];
  const last = chartPoints.value[chartPoints.value.length - 1];
  return `${throughputLinePath.value} L${last.x.toFixed(1)},${baseY} L${first.x.toFixed(1)},${baseY} Z`;
});

const rejectRatioLinePath = computed(() =>
  chartPoints.value.map((p, idx) => `${idx === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.yR.toFixed(1)}`).join(" ")
);

const errorBreakdownEntries = computed(() => {
  const counts = (selectedRunReport.value?.quality_report?.error_code_counts || {}) as Record<
    string,
    number
  >;
  const entries = Object.entries(counts);
  const maxVal = Math.max(1, ...entries.map(([, v]) => v));
  return entries.map(([code, count]) => ({
    code,
    count,
    pct: Math.round((count / maxVal) * 100),
  }));
});

const rejectedSampleColumns: TableColumn[] = [
  { key: "error_code", label: "错误码", width: "160px" },
  { key: "error_reason", label: "违规原因" },
  { key: "raw_record", label: "原始记录快照" },
];

const outboxColumns: TableColumn[] = [
  { key: "id", label: "ID", width: "70px" },
  { key: "event_type", label: "事件类型" },
  { key: "aggregate_id", label: "关联 Run", width: "100px" },
  { key: "status", label: "状态", width: "120px" },
  { key: "retry_count", label: "重试", align: "right", width: "70px" },
  { key: "dispatched_at", label: "投递时间", width: "130px" },
];

function applyRouteSelection() {
  const qTab = String(route.query.tab || "");
  if (qTab === "approvals" || qTab === "runs" || qTab === "outbox") {
    activeTab.value = qTab;
  }
  const qPrep = Number(route.query.prep || 0);
  if (qPrep && preparations.value.some((p) => p.id === qPrep)) {
    selectedPrep.value = preparations.value.find((p) => p.id === qPrep) || null;
  }
  const qRun = Number(route.query.run || 0);
  if (qRun && runs.value.some((r) => r.id === qRun)) {
    void viewRunReport(qRun);
  }
}

async function loadAll() {
  loading.value = true;
  loadError.value = "";
  const pid = auth.activeProjectId;
  try {
    const [preps, rList, users] = await Promise.all([
      api.listPreparations(pid),
      api.listRuns(pid),
      api.listUsers().catch(() => []),
    ]);
    preparations.value = preps as ExtendedPreparation[];
    runs.value = rList;
    allUsers.value = users;

    try {
      outboxEvents.value = await api.listOutbox(pid);
    } catch {
      outboxEvents.value = [];
    }

    if (preps.length > 0) {
      if (!selectedPrep.value || !preps.some((p) => p.id === selectedPrep.value!.id)) {
        selectedPrep.value = preps[0] as ExtendedPreparation;
      } else {
        selectedPrep.value =
          (preps.find((p) => p.id === selectedPrep.value!.id) as ExtendedPreparation) ||
          (preps[0] as ExtendedPreparation);
      }
    } else {
      selectedPrep.value = null;
    }

    if (rList.length > 0) {
      const targetRunId =
        selectedRunReport.value?.execution_run?.id &&
        rList.some((r) => r.id === selectedRunReport.value!.execution_run.id)
          ? selectedRunReport.value!.execution_run.id
          : rList[0].id;
      await viewRunReport(targetRunId);
    } else {
      selectedRunReport.value = null;
    }
  } catch (err) {
    loadError.value = err instanceof ApiError ? err.detail : String(err);
    toast.error(err, "加载运行与审批数据失败");
  } finally {
    loading.value = false;
  }
}

async function handleApprove(prepId: number, slotRole: string, decision: string) {
  busy.value = true;
  try {
    selectedPrep.value = (await api.approvePreparation(
      auth.activeProjectId,
      prepId,
      slotRole,
      decision,
      getSlotComment(prepId, slotRole)
    )) as ExtendedPreparation;
    toast.success(
      `审批槽位 ${getRoleMeta(slotRole).label} 已${decision === "approved" ? "通过" : "驳回"}`
    );
    await loadAll();
  } catch (err) {
    toast.error(err, "审批决策提交失败");
  } finally {
    busy.value = false;
  }
}

async function confirmCommit() {
  if (!commitDialogPrep.value) return;
  const prep = commitDialogPrep.value;
  busy.value = true;
  try {
    const res = await api.commitPreparation(auth.activeProjectId, prep.id);
    commitDialogPrep.value = null;
    toast.success(
      `Commit 成功 · Run #${res.execution_run.id} 已入队`,
      `签发一次性 Capability: ${res.capability_jti}`
    );
    await loadAll();
    await viewRunReport(res.execution_run.id);
    activeTab.value = "runs";
  } catch (err) {
    toast.error(err, "Commit 签发失败");
  } finally {
    busy.value = false;
  }
}

async function handleDispatchOutbox() {
  busy.value = true;
  try {
    const res = await api.dispatchOutbox(auth.activeProjectId, dispatchMode.value);
    toast.success(`已投递 ${res.dispatched_count} 条 Outbox 事件`, `执行模式: ${res.mode}`);
    await loadAll();
  } catch (err) {
    toast.error(err, "投递 Outbox 失败");
  } finally {
    busy.value = false;
  }
}

async function handleExecuteRun(runId: number) {
  busy.value = true;
  try {
    const res = await api.executeRun(auth.activeProjectId, runId, dispatchMode.value);
    toast.success(`Run #${res.id} 执行完成`, `当前状态：${res.status}`);
    await loadAll();
    await viewRunReport(runId);
  } catch (err) {
    toast.error(err, "触发数据面执行失败");
    await loadAll();
    await viewRunReport(runId).catch(() => {});
  } finally {
    busy.value = false;
  }
}

async function confirmCancelRun() {
  if (!cancelDialogRun.value) return;
  const target = cancelDialogRun.value;
  busy.value = true;
  try {
    const res = await api.cancelRun(
      auth.activeProjectId,
      target.id,
      "操作员控制台触发运行中止"
    );
    cancelDialogRun.value = null;
    toast.warning(`Run #${res.id} 已中止`, "任务已停止且未污染正式表");
    await loadAll();
    await viewRunReport(res.id);
  } catch (err) {
    toast.error(err, "中止任务失败");
  } finally {
    busy.value = false;
  }
}

async function confirmRollback() {
  if (!rollbackDialogRun.value) return;
  const target = rollbackDialogRun.value;
  busy.value = true;
  try {
    const res = await api.rollbackRun(
      auth.activeProjectId,
      target.id,
      rollbackReason.value || "操作员控制台触发受管回滚"
    );
    selectedRunReport.value = res;
    rollbackDialogRun.value = null;
    toast.success(
      `Run #${target.id} 已执行受管回滚`,
      String(res.rollback_summary?.action || "")
    );
    await loadAll();
  } catch (err) {
    toast.error(err, "受管回滚失败");
  } finally {
    busy.value = false;
  }
}

async function viewRunReport(runId: number) {
  selectedRunReport.value = await api.getRunReport(auth.activeProjectId, runId);
}

onMounted(async () => {
  await loadAll();
  applyRouteSelection();
});
watch(() => auth.activeProjectId, loadAll);
watch(() => route.query, applyRouteSelection);
</script>

<template>
  <div class="stack">
    <header class="page-header">
      <div>
        <h1 class="page-title">审批与运行中心</h1>
        <p class="page-subtitle">
          四眼职责分离审批队列 · Ed25519 单次 Capability 签发 · 流式监控与受管回滚
        </p>
      </div>
      <div class="page-actions">
        <div class="seg-control" role="group" aria-label="执行模式切换">
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': dispatchMode === 'inline' }"
            @click="dispatchMode = 'inline'"
          >
            Inline 直跑
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': dispatchMode === 'celery' }"
            @click="dispatchMode = 'celery'"
          >
            Celery 异步
          </button>
        </div>
        <UiButton variant="secondary" size="sm" :icon="RefreshCw" :loading="loading" @click="loadAll">
          刷新
        </UiButton>
      </div>
    </header>

    <UiTabs v-model="activeTab" :tabs="mainTabs" />

    <UiSkeleton v-if="loading && preparations.length === 0 && runs.length === 0" variant="panel" />

    <UiEmpty
      v-else-if="loadError && preparations.length === 0 && runs.length === 0"
      :icon="ShieldAlert"
      title="加载审批与运行数据失败"
      :description="loadError"
    >
      <template #action>
        <UiButton variant="primary" size="sm" @click="loadAll">重试</UiButton>
      </template>
    </UiEmpty>

    <!-- Tab 1: Approvals -->
    <div v-else-if="activeTab === 'approvals'" class="master-detail">
      <aside class="list-pane">
        <UiEmpty
          v-if="preparations.length === 0"
          compact
          :icon="ShieldCheck"
          title="暂无 Prepare 准备单"
          description="在 Pipeline Studio 冻结版本后点击「提交审批」生成准备单。"
        />
        <div v-else class="item-list">
          <button
            v-for="p in preparations"
            :key="p.id"
            type="button"
            class="side-item"
            :class="{ 'is-selected': selectedPrep?.id === p.id }"
            @click="selectedPrep = p"
          >
            <div class="side-top">
              <span class="side-title tabular">准备单 #{{ p.id }}</span>
              <UiRiskTag :risk="p.risk_level" />
            </div>
            <div class="side-mid">
              <span class="mono muted">Pipeline #{{ p.pipeline_id }} · v{{ p.pipeline_version_id }}</span>
              <UiBadge tone="neutral" mono>{{ p.environment.toUpperCase() }}</UiBadge>
            </div>
            <div class="side-bottom">
              <UiStatus :status="p.status" />
              <UiTime :value="p.created_at" />
            </div>
          </button>
        </div>
      </aside>

      <section class="detail-pane stack">
        <template v-if="selectedPrep">
          <UiCard>
            <div class="stack">
              <PipelineStepper :steps="buildStepsFromPrep(selectedPrep)" compact />

              <div class="prep-header">
                <div>
                  <div class="row">
                    <h2 class="detail-title tabular">Preparation #{{ selectedPrep.id }}</h2>
                    <UiRiskTag :risk="selectedPrep.risk_level" />
                    <UiSensitivityTag :level="selectedPrep.max_sensitivity_level" />
                    <UiBadge
                      :tone="POLICY_DECISION_MAP[selectedPrep.policy_decision]?.tone || 'neutral'"
                    >
                      {{ POLICY_DECISION_MAP[selectedPrep.policy_decision]?.label || selectedPrep.policy_decision }}
                    </UiBadge>
                    <UiStatus :status="selectedPrep.status" show-raw />
                  </div>
                  <p class="policy-reason">{{ selectedPrep.policy_reason }}</p>
                </div>
                <div class="row" v-if="selectedPrep.policy_rules?.length">
                  <UiBadge
                    v-for="rule in selectedPrep.policy_rules"
                    :key="rule"
                    tone="neutral"
                    mono
                    :title="POLICY_RULE_MAP[rule] || rule"
                  >
                    {{ POLICY_RULE_MAP[rule] || rule }}
                  </UiBadge>
                </div>
              </div>

              <!-- 冻结事实 -->
              <div class="facts-panel">
                <div class="facts-hashes">
                  <div class="hash-row">
                    <span class="tertiary">制品 SHA256</span>
                    <UiHash :value="selectedPrep.artifact_sha256" />
                  </div>
                  <div class="hash-row">
                    <span class="tertiary">输入指纹 SHA256</span>
                    <UiHash :value="selectedPrep.input_fingerprint_sha256" />
                  </div>
                  <div class="hash-row">
                    <span class="tertiary">申请人</span>
                    <span class="fact-val">{{ resolveUser(selectedPrep.requested_by) }}</span>
                  </div>
                </div>

                <div class="facts-grid">
                  <div class="fact-box">
                    <div class="fact-box-title">资源范围 (Resource Scope)</div>
                    <dl class="kv-list">
                      <div
                        v-for="item in formatFactEntries(selectedPrep.resource_scope)"
                        :key="item.key"
                        class="kv-row"
                      >
                        <dt>{{ item.label }}</dt>
                        <dd class="mono">{{ item.value }}</dd>
                      </div>
                    </dl>
                  </div>

                  <div class="fact-box">
                    <div class="fact-box-title">影响分析 (Impact Analysis)</div>
                    <dl class="kv-list">
                      <div
                        v-for="item in formatFactEntries(selectedPrep.impact_analysis)"
                        :key="item.key"
                        class="kv-row"
                      >
                        <dt>{{ item.label }}</dt>
                        <dd class="mono tabular">{{ item.value }}</dd>
                      </div>
                    </dl>
                  </div>

                  <div class="fact-box">
                    <div class="fact-box-title">执行预算配额 (Supervision Budget)</div>
                    <dl class="kv-list">
                      <div
                        v-for="item in formatFactEntries(selectedPrep.budget)"
                        :key="item.key"
                        class="kv-row"
                      >
                        <dt>{{ item.label }}</dt>
                        <dd class="mono tabular">{{ item.value }}</dd>
                      </div>
                    </dl>
                  </div>

                  <div class="fact-box">
                    <div class="fact-box-title">受管回滚方案 (Rollback Plan)</div>
                    <dl class="kv-list">
                      <div
                        v-for="item in formatFactEntries(selectedPrep.rollback_plan)"
                        :key="item.key"
                        class="kv-row"
                      >
                        <dt>{{ item.label }}</dt>
                        <dd class="mono">{{ item.value }}</dd>
                      </div>
                    </dl>
                  </div>
                </div>
              </div>

              <!-- 审批槽位（并排卡片） -->
              <div>
                <div class="sub-label">四眼职责分离审批槽位</div>
                <div v-if="selectedPrep.approval_slots.length === 0" class="muted">
                  当前策略决策无需人工审批槽位，Operator 可直接签发 Commit。
                </div>
                <div v-else class="slots-grid">
                  <div
                    v-for="slot in selectedPrep.approval_slots"
                    :key="slot.id"
                    class="slot-card"
                  >
                    <div class="row-between">
                      <div>
                        <div class="slot-role">{{ getRoleMeta(slot.slot_role).label }}</div>
                        <div class="tertiary mono">{{ slot.slot_role }}</div>
                      </div>
                      <UiStatus :status="slot.decision" />
                    </div>

                    <div v-if="slot.decision !== 'pending'" class="slot-decided">
                      <div class="slot-meta">
                        <span>审批人：{{ resolveUser(slot.decided_by) }}</span>
                        <UiTime :value="slot.decided_at" />
                      </div>
                      <div v-if="slot.comment" class="slot-comment">“{{ slot.comment }}”</div>
                    </div>

                    <template v-else-if="selectedPrep.status === 'pending_approval'">
                      <UiField label="审批意见">
                        <UiInput
                          :model-value="getSlotComment(selectedPrep.id, slot.slot_role)"
                          placeholder="输入审批核对意见"
                          @update:model-value="
                            setSlotComment(selectedPrep.id, slot.slot_role, String($event))
                          "
                        />
                      </UiField>

                      <div
                        v-if="slotDisabledReason(selectedPrep, slot.slot_role)"
                        class="sod-inline-hint"
                      >
                        <ShieldAlert :size="13" />
                        <span>{{ slotDisabledReason(selectedPrep, slot.slot_role) }}</span>
                      </div>

                      <div class="row" style="justify-content: flex-end">
                        <UiButton
                          size="sm"
                          variant="danger"
                          :loading="busy"
                          :disabled="Boolean(slotDisabledReason(selectedPrep, slot.slot_role))"
                          :disabled-reason="slotDisabledReason(selectedPrep, slot.slot_role)"
                          @click="handleApprove(selectedPrep.id, slot.slot_role, 'rejected')"
                        >
                          驳回
                        </UiButton>
                        <UiButton
                          size="sm"
                          variant="primary"
                          :loading="busy"
                          :disabled="Boolean(slotDisabledReason(selectedPrep, slot.slot_role))"
                          :disabled-reason="slotDisabledReason(selectedPrep, slot.slot_role)"
                          @click="handleApprove(selectedPrep.id, slot.slot_role, 'approved')"
                        >
                          通过
                        </UiButton>
                      </div>
                    </template>
                  </div>
                </div>
              </div>

              <!-- Operator Commit Bar -->
              <div class="commit-bar">
                <div class="commit-hint">
                  <KeyRound :size="15" />
                  <span>
                    仅 Operator 在全部审批槽位通过后，可签发 5 分钟有效的 Ed25519 单次 Capability 并入队执行。
                  </span>
                </div>
                <UiButton
                  variant="primary"
                  :icon="KeyRound"
                  :loading="busy"
                  :disabled="!isOperator || selectedPrep.status !== 'approved'"
                  :disabled-reason="
                    !isOperator
                      ? '需要 operator 角色才能执行 Commit 签发'
                      : `准备单当前为 ${selectedPrep.status}，需全部审批通过 (approved) 后才可 Commit`
                  "
                  @click="commitDialogPrep = selectedPrep"
                >
                  Commit 并签发一次性执行令牌
                </UiButton>
              </div>
            </div>
          </UiCard>
        </template>

        <UiEmpty
          v-else
          :icon="ShieldCheck"
          title="未选择准备单"
          description="从左侧队列中选择一条准备单查看冻结事实与四眼审批状态。"
        />
      </section>
    </div>

    <!-- Tab 2: Execution Runs -->
    <div v-else-if="activeTab === 'runs'" class="master-detail">
      <aside class="list-pane">
        <UiEmpty
          v-if="runs.length === 0"
          compact
          :icon="Activity"
          title="暂无执行记录"
          description="在审批队列完成 Commit 签发后，将在此生成受管执行实例。"
        />
        <div v-else class="item-list">
          <button
            v-for="r in runs"
            :key="r.id"
            type="button"
            class="side-item"
            :class="{ 'is-selected': activeRun?.id === r.id }"
            @click="viewRunReport(r.id)"
          >
            <div class="side-top">
              <span class="side-title tabular">Run #{{ r.id }}</span>
              <UiStatus :status="r.status" />
            </div>
            <div class="side-mid">
              <span class="mono muted">Prep #{{ r.preparation_id }} · Pipe #{{ r.pipeline_id }}</span>
            </div>
            <div class="side-bottom">
              <code class="mono tertiary">{{ r.capability_jti.slice(0, 12) }}…</code>
              <UiTime :value="r.created_at" />
            </div>
          </button>
        </div>
      </aside>

      <section class="detail-pane stack">
        <template v-if="activeRun && selectedRunReport">
          <UiCard>
            <div class="stack">
              <div class="row-between" style="flex-wrap: wrap">
                <div class="row">
                  <h2 class="detail-title tabular">ExecutionRun #{{ activeRun.id }}</h2>
                  <UiStatus :status="activeRun.status" show-raw />
                  <UiHash :value="activeRun.capability_jti" prefix="JTI" />
                </div>

                <div class="row">
                  <UiButton
                    v-if="activeRun.status === 'queued'"
                    size="sm"
                    variant="primary"
                    :icon="Play"
                    :loading="busy"
                    :disabled="!isOperator"
                    disabled-reason="需要 operator 角色才能执行数据面"
                    @click="handleExecuteRun(activeRun.id)"
                  >
                    执行数据面
                  </UiButton>
                  <UiButton
                    v-if="['queued', 'running'].includes(activeRun.status)"
                    size="sm"
                    variant="danger"
                    :icon="Square"
                    :loading="busy"
                    :disabled="!isOperator"
                    disabled-reason="需要 operator 角色才能中止任务"
                    @click="cancelDialogRun = activeRun"
                  >
                    中止任务
                  </UiButton>
                  <UiButton
                    v-if="['aborted', 'failed', 'succeeded'].includes(activeRun.status)"
                    size="sm"
                    variant="danger"
                    :icon="RotateCcw"
                    :loading="busy"
                    :disabled="!isOperator"
                    disabled-reason="需要 operator 角色才能执行受管回滚"
                    @click="rollbackDialogRun = activeRun"
                  >
                    执行受管回滚
                  </UiButton>
                </div>
              </div>

              <PipelineStepper :steps="runSteps" compact />

              <!-- Status Conclusion Banner -->
              <div v-if="runBanner" class="run-banner" :class="`tone-${runBanner.tone}`">
                <CheckCircle2 v-if="runBanner.tone === 'success'" :size="18" />
                <XCircle v-else-if="runBanner.tone === 'danger'" :size="18" />
                <RotateCcw v-else-if="runBanner.tone === 'neutral'" :size="18" />
                <Activity v-else :size="18" />
                <div>
                  <div class="banner-title">{{ runBanner.title }}</div>
                  <div class="banner-text">{{ runBanner.text }}</div>
                </div>
              </div>

              <!-- Metrics Grid -->
              <div class="metrics-grid">
                <div class="metric-cell">
                  <span class="metric-label">读取行数</span>
                  <span class="metric-val tabular">
                    {{ formatNumber(selectedRunReport.metrics?.read_rows) }}
                  </span>
                </div>
                <div class="metric-cell">
                  <span class="metric-label">有效写入行</span>
                  <span class="metric-val tabular success-text">
                    {{ formatNumber(selectedRunReport.quality_report?.valid_rows ?? 0) }}
                  </span>
                </div>
                <div class="metric-cell">
                  <span class="metric-label">分流拒绝行</span>
                  <span class="metric-val tabular danger-text">
                    {{ formatNumber(selectedRunReport.quality_report?.rejected_rows ?? 0) }}
                    <small class="muted">
                      ({{ formatPercent(selectedRunReport.quality_report?.reject_ratio ?? 0, 1) }})
                    </small>
                  </span>
                </div>
                <div class="metric-cell">
                  <span class="metric-label">写入字节</span>
                  <span class="metric-val tabular">
                    {{ formatBytes(selectedRunReport.metrics?.written_bytes) }}
                  </span>
                </div>
                <div class="metric-cell">
                  <span class="metric-label">执行耗时</span>
                  <span class="metric-val tabular">
                    {{ formatDuration(selectedRunReport.metrics?.duration_seconds) }}
                  </span>
                </div>
                <div class="metric-cell">
                  <span class="metric-label">平均吞吐</span>
                  <span class="metric-val tabular">
                    {{ formatNumber(selectedRunReport.metrics?.throughput_rows_per_sec, 1) }} rows/s
                  </span>
                </div>
                <div class="metric-cell">
                  <span class="metric-label">输出放大比</span>
                  <span class="metric-val tabular">
                    {{ selectedRunReport.metrics?.output_amplification ?? "-" }}
                  </span>
                </div>
                <div class="metric-cell">
                  <span class="metric-label">执行引擎</span>
                  <span class="metric-val mono">
                    {{ selectedRunReport.metrics?.execution_engine_mode || "-" }}
                  </span>
                </div>
                <div class="metric-cell metric-wide">
                  <span class="metric-label">增量水位线推进</span>
                  <span class="metric-val mono">
                    {{ selectedRunReport.metrics?.previous_watermark ?? "初始" }}
                    →
                    {{ selectedRunReport.metrics?.next_watermark ?? "-" }}
                  </span>
                </div>
              </div>

              <!-- Throughput + Reject Ratio Chart -->
              <div v-if="chartPoints.length" class="chart-card">
                <div class="row-between" style="margin-bottom: 8px">
                  <span class="sub-label" style="margin: 0">
                    分批流式吞吐量与拒绝率趋势
                  </span>
                  <div class="row">
                    <span class="legend-tag">
                      <i class="swatch-accent" /> 吞吐 (rows/s)
                    </span>
                    <span class="legend-tag">
                      <i class="swatch-danger" /> 拒绝率 (%)
                    </span>
                    <span class="tertiary tabular">{{ chartPoints.length }} 批采样</span>
                  </div>
                </div>

                <div class="chart-wrap">
                  <svg
                    :viewBox="`0 0 ${chartBox.w} ${chartBox.h}`"
                    class="chart-svg"
                    role="img"
                    aria-label="吞吐量与拒绝率趋势图"
                  >
                    <defs>
                      <linearGradient id="throughput-fill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.24" />
                        <stop offset="100%" stop-color="var(--accent)" stop-opacity="0.01" />
                      </linearGradient>
                    </defs>

                    <!-- Grid lines -->
                    <line
                      v-for="frac in [0, 0.5, 1]"
                      :key="frac"
                      :x1="chartBox.padL"
                      :x2="chartBox.w - chartBox.padR"
                      :y1="chartBox.padT + (chartBox.h - chartBox.padT - chartBox.padB) * frac"
                      :y2="chartBox.padT + (chartBox.h - chartBox.padT - chartBox.padB) * frac"
                      class="chart-grid-line"
                    />

                    <!-- Axis Labels -->
                    <text :x="chartBox.padL - 6" :y="chartBox.padT + 4" class="axis-text" text-anchor="end">
                      {{ formatNumber(maxThroughputVal, 0) }}
                    </text>
                    <text :x="chartBox.padL - 6" :y="chartBox.h - chartBox.padB + 3" class="axis-text" text-anchor="end">
                      0
                    </text>
                    <text :x="chartBox.w - chartBox.padR + 6" :y="chartBox.padT + 4" class="axis-text axis-danger">
                      100%
                    </text>
                    <text :x="chartBox.w - chartBox.padR + 6" :y="chartBox.h - chartBox.padB + 3" class="axis-text axis-danger">
                      0%
                    </text>

                    <path :d="throughputAreaPath" fill="url(#throughput-fill)" />
                    <path :d="throughputLinePath" fill="none" stroke="var(--accent)" stroke-width="2" />
                    <path
                      :d="rejectRatioLinePath"
                      fill="none"
                      stroke="var(--danger)"
                      stroke-width="1.5"
                      stroke-dasharray="4 3"
                    />

                    <!-- Interactive Hover Points -->
                    <g v-for="(pt, idx) in chartPoints" :key="pt.batchNo">
                      <text :x="pt.x" :y="chartBox.h - 6" class="axis-text" text-anchor="middle">
                        B{{ pt.batchNo }}
                      </text>
                      <circle
                        :cx="pt.x"
                        :cy="pt.yT"
                        :r="hoveredBatchIdx === idx ? 5 : 3"
                        fill="var(--accent)"
                        stroke="var(--bg-surface)"
                        stroke-width="1.5"
                      />
                      <circle
                        :cx="pt.x"
                        :cy="pt.yR"
                        :r="hoveredBatchIdx === idx ? 4 : 2.5"
                        fill="var(--danger)"
                      />
                      <rect
                        :x="pt.x - 16"
                        :y="chartBox.padT"
                        width="32"
                        :height="chartBox.h - chartBox.padT - chartBox.padB"
                        fill="transparent"
                        style="cursor: crosshair"
                        @mouseenter="hoveredBatchIdx = idx"
                        @mouseleave="hoveredBatchIdx = null"
                      />
                    </g>
                  </svg>

                  <div v-if="hoveredBatchIdx !== null && chartPoints[hoveredBatchIdx]" class="chart-tooltip">
                    <span class="mono">Batch #{{ chartPoints[hoveredBatchIdx].batchNo }}</span>
                    <span class="tabular">
                      吞吐 {{ formatNumber(chartPoints[hoveredBatchIdx].throughput, 1) }} rows/s
                    </span>
                    <span class="tabular danger-text">
                      拒绝率 {{ formatPercent(chartPoints[hoveredBatchIdx].rejectRatio, 1) }}
                    </span>
                  </div>
                </div>
              </div>

              <!-- Supervision Warnings -->
              <div v-if="selectedRunReport.metrics?.supervision_warnings?.length" class="warn-box">
                <div class="row" style="margin-bottom: 6px">
                  <AlertTriangle :size="15" />
                  <strong>运行时监督预警</strong>
                </div>
                <ul class="warn-list">
                  <li v-for="w in selectedRunReport.metrics.supervision_warnings" :key="w.rule_code">
                    {{ w.message }}
                  </li>
                </ul>
              </div>

              <!-- Quality Breakdown + Rejected Samples -->
              <div v-if="errorBreakdownEntries.length || selectedRunReport.quality_report?.sample_rejected_records?.length" class="stack-sm">
                <div class="row-between">
                  <span class="sub-label" style="margin: 0">质量分流与异常样本</span>
                  <code class="tertiary mono">
                    error_table: {{ selectedRunReport.quality_report?.error_table || "-" }}
                  </code>
                </div>

                <div v-if="errorBreakdownEntries.length" class="error-bars">
                  <div v-for="e in errorBreakdownEntries" :key="e.code" class="err-bar-row">
                    <span class="mono err-code">{{ e.code }}</span>
                    <div class="err-track">
                      <div class="err-fill" :style="{ width: `${Math.max(4, e.pct)}%` }" />
                    </div>
                    <span class="tabular err-cnt">{{ formatNumber(e.count) }} 行</span>
                  </div>
                </div>

                <UiTable
                  v-if="selectedRunReport.quality_report?.sample_rejected_records?.length"
                  :columns="rejectedSampleColumns"
                  :rows="selectedRunReport.quality_report.sample_rejected_records"
                  dense
                  max-height="220px"
                >
                  <template #cell-error_code="{ value }">
                    <UiBadge tone="danger" mono>{{ value }}</UiBadge>
                  </template>
                  <template #cell-raw_record="{ value }">
                    <code class="mono muted">{{ JSON.stringify(value) }}</code>
                  </template>
                </UiTable>
              </div>

              <!-- Root Cause Diagnosis -->
              <div v-if="selectedRunReport.diagnosis" class="diagnosis-card">
                <div class="row">
                  <ShieldAlert :size="16" class="diag-ico" />
                  <h3 class="diag-title">
                    {{
                      ROOT_CAUSE_MAP[selectedRunReport.diagnosis.root_cause_category] ||
                      selectedRunReport.diagnosis.root_cause_category
                    }}
                  </h3>
                  <UiBadge tone="danger" mono>
                    {{ selectedRunReport.diagnosis.root_cause_category }}
                  </UiBadge>
                </div>
                <p class="diag-summary">{{ selectedRunReport.diagnosis.summary }}</p>
                <ol v-if="selectedRunReport.diagnosis.remediation_steps?.length" class="diag-steps">
                  <li v-for="step in selectedRunReport.diagnosis.remediation_steps" :key="step">
                    {{ step }}
                  </li>
                </ol>
              </div>

              <!-- Terminal Execution Logs -->
              <div v-if="selectedRunReport.metrics?.execution_logs?.length" class="logs-panel">
                <button
                  type="button"
                  class="logs-toggle"
                  @click="logsExpanded = !logsExpanded"
                >
                  <span class="row">
                    <ChevronDown v-if="logsExpanded" :size="14" />
                    <ChevronRight v-else :size="14" />
                    <Terminal :size="14" />
                    <span>数据面运行日志 ({{ selectedRunReport.metrics.execution_logs.length }} 行)</span>
                  </span>
                </button>
                <div v-if="logsExpanded" class="logs-body mono">
                  <div
                    v-for="(log, idx) in selectedRunReport.metrics.execution_logs"
                    :key="idx"
                    class="log-line"
                  >
                    <span class="log-ts">[{{ log.ts }}]</span>
                    <span class="log-lvl" :class="`lvl-${String(log.level || 'INFO').toUpperCase()}`">
                      [{{ log.level }}]
                    </span>
                    <span class="log-stage">[{{ log.stage }}]</span>
                    <span class="log-msg">{{ log.message }}</span>
                  </div>
                </div>
              </div>
            </div>
          </UiCard>
        </template>

        <UiEmpty
          v-else
          :icon="Activity"
          title="未选择执行实例"
          description="从左侧列表选择一个 Run 查看监控度量、质量分流与可解释根因诊断。"
        />
      </section>
    </div>

    <!-- Tab 3: Outbox -->
    <UiCard
      v-else
      title="Transactional Outbox 投递队列"
      subtitle="事务原子落库的执行调度事件，确保 Capability 签发与事件投递不丢不重"
    >
      <template #actions>
        <UiButton
          variant="primary"
          size="sm"
          :icon="Send"
          :loading="busy"
          :disabled="!isOperator || pendingOutboxCount === 0"
          :disabled-reason="
            !isOperator
              ? '需要 operator 角色才能投递 Outbox 事件'
              : '当前没有待投递 (pending) 的 Outbox 事件'
          "
          @click="handleDispatchOutbox"
        >
          投递待处理事件 ({{ pendingOutboxCount }})
        </UiButton>
      </template>

      <UiTable :columns="outboxColumns" :rows="outboxEvents" row-key="id" dense>
        <template #cell-id="{ value }">
          <span class="mono tabular">#{{ value }}</span>
        </template>
        <template #cell-event_type="{ value }">
          <div class="row">
            <span>{{ getEventMeta(String(value)).label }}</span>
            <code class="tertiary mono">{{ value }}</code>
          </div>
        </template>
        <template #cell-aggregate_id="{ value }">
          <span class="mono tabular">Run #{{ value }}</span>
        </template>
        <template #cell-status="{ value }">
          <UiStatus :status="String(value)" />
        </template>
        <template #cell-dispatched_at="{ value }">
          <UiTime :value="value ? String(value) : null" fallback="待投递" />
        </template>
        <template #empty>
          <UiEmpty
            compact
            :icon="Send"
            title="暂无 Outbox 事件"
            description="仅 Operator / Auditor / Security Checker 可查看 Outbox，完成 Commit 后将写入此队列。"
          />
        </template>
      </UiTable>
    </UiCard>

    <!-- Commit Confirmation Dialog -->
    <UiDialog
      :open="Boolean(commitDialogPrep)"
      :title="`Commit 准备单 #${commitDialogPrep?.id || ''}`"
      description="将为该准备单签发 5 分钟有效的 Ed25519 单次 Capability 令牌，并写入 Transactional Outbox 事件队列，同时锁定防重放 jti。"
      confirm-label="确认签发并提交"
      :loading="busy"
      @close="commitDialogPrep = null"
      @confirm="confirmCommit"
    />

    <!-- Cancel Confirmation Dialog -->
    <UiDialog
      :open="Boolean(cancelDialogRun)"
      :title="`中止执行实例 Run #${cancelDialogRun?.id || ''}`"
      description="中止后将标记任务为硬中断 (aborted) 并停止 SeaTunnel 作业，正式表不受影响。"
      confirm-label="确认中止"
      danger
      :loading="busy"
      @close="cancelDialogRun = null"
      @confirm="confirmCancelRun"
    />

    <!-- Managed Rollback Confirmation Dialog -->
    <UiDialog
      :open="Boolean(rollbackDialogRun)"
      :title="`执行受管回滚 · Run #${rollbackDialogRun?.id || ''}`"
      :description="
        rollbackDialogRun?.status === 'succeeded'
          ? '该任务已完成原子 Swap，回滚将执行「切回历史备份表」以恢复正式表数据，并写入证据账本。'
          : '该任务尚未发布到正式表，回滚将执行「清理临时影子表」并释放资源，正式表保持洁净。'
      "
      confirm-label="执行受管回滚"
      danger
      :loading="busy"
      @close="rollbackDialogRun = null"
      @confirm="confirmRollback"
    >
      <UiField label="回滚原因说明" required>
        <UiInput v-model="rollbackReason" placeholder="填写受管回滚审计原因" />
      </UiField>
    </UiDialog>
  </div>
</template>

<style scoped>
.seg-control {
  display: inline-flex;
  padding: 2px;
  border-radius: var(--radius-control);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
}

.seg-btn {
  padding: 4px 10px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
}

.seg-btn.is-active {
  background-color: var(--bg-surface);
  color: var(--text-primary);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.12);
}

.master-detail {
  display: grid;
  grid-template-columns: 320px minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
}

@media (max-width: 1024px) {
  .master-detail {
    grid-template-columns: 1fr;
  }
}

.list-pane {
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  padding: var(--space-3);
}

.item-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 680px;
  overflow-y: auto;
}

.side-item {
  width: 100%;
  padding: 10px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  background: transparent;
  cursor: pointer;
  text-align: left;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.side-item:hover {
  background-color: var(--bg-subtle);
}

.side-item.is-selected {
  background-color: var(--accent-soft);
  border-color: var(--accent-border);
}

.side-top,
.side-mid,
.side-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.side-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.detail-title {
  font-size: var(--text-lg);
  font-weight: 600;
}

.prep-header {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.policy-reason {
  margin-top: 6px;
  font-size: var(--text-sm);
  color: var(--text-secondary);
}

.facts-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-control);
  background-color: var(--bg-app);
  border: 1px solid var(--border);
}

.facts-hashes {
  display: flex;
  align-items: center;
  gap: var(--space-4);
  flex-wrap: wrap;
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--border);
}

.hash-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.fact-val {
  font-size: var(--text-xs);
  color: var(--text-primary);
  font-weight: 500;
}

.facts-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

@media (max-width: 780px) {
  .facts-grid {
    grid-template-columns: 1fr;
  }
}

.fact-box {
  padding: 10px 12px;
  border-radius: var(--radius-control);
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
}

.fact-box-title {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 8px;
}

.kv-list {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.kv-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  font-size: var(--text-xs);
}

.kv-row dt {
  color: var(--text-tertiary);
}

.kv-row dd {
  margin: 0;
  color: var(--text-primary);
  text-align: right;
  word-break: break-all;
}

.sub-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 8px;
}

.slots-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
}

@media (max-width: 780px) {
  .slots-grid {
    grid-template-columns: 1fr;
  }
}

.slot-card {
  padding: 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.slot-role {
  font-size: var(--text-sm);
  font-weight: 600;
}

.slot-decided {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-top: 6px;
  border-top: 1px solid var(--border);
}

.slot-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.slot-comment {
  font-size: var(--text-xs);
  color: var(--text-primary);
}

.sod-inline-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 8px;
  border-radius: var(--radius-control);
  background-color: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
  font-size: var(--text-2xs);
}

.commit-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding: 12px;
  border-radius: var(--radius-control);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
}

.commit-hint {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.run-banner {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
}

.run-banner.tone-success {
  background-color: var(--success-soft);
  border-color: var(--success-border);
  color: var(--success);
}

.run-banner.tone-danger {
  background-color: var(--danger-soft);
  border-color: var(--danger-border);
  color: var(--danger);
}

.run-banner.tone-neutral {
  background-color: var(--bg-subtle);
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.run-banner.tone-info {
  background-color: var(--info-soft);
  border-color: var(--info-border);
  color: var(--info);
}

.banner-title {
  font-size: var(--text-sm);
  font-weight: 600;
}

.banner-text {
  margin-top: 2px;
  font-size: var(--text-xs);
  color: var(--text-primary);
}

.metrics-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}

@media (max-width: 780px) {
  .metrics-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.metric-cell {
  padding: 9px 11px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.metric-wide {
  grid-column: span 2;
}

.metric-label {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.metric-val {
  font-size: var(--text-md);
  font-weight: 600;
  color: var(--text-primary);
}

.metric-val.mono {
  font-size: var(--text-xs);
  overflow-wrap: anywhere;
  line-height: 1.4;
}

.success-text {
  color: var(--success);
}

.danger-text {
  color: var(--danger);
}

.chart-card {
  padding: 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
}

.legend-tag {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: var(--text-2xs);
  color: var(--text-secondary);
}

.swatch-accent,
.swatch-danger {
  display: inline-block;
  width: 10px;
  height: 2px;
}

.swatch-accent {
  background-color: var(--accent);
}

.swatch-danger {
  border-top: 2px dashed var(--danger);
}

.chart-wrap {
  position: relative;
}

.chart-svg {
  width: 100%;
  height: 164px;
  display: block;
}

.chart-grid-line {
  stroke: var(--border);
  stroke-width: 1;
}

.axis-text {
  fill: var(--text-tertiary);
  font-size: 10px;
  font-family: var(--font-mono);
}

.axis-danger {
  fill: var(--danger);
}

.chart-tooltip {
  position: absolute;
  top: 6px;
  right: 52px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 9px;
  border-radius: var(--radius-control);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-strong);
  font-size: var(--text-2xs);
  color: var(--text-primary);
}

.warn-box {
  padding: 10px 12px;
  border-radius: var(--radius-control);
  background-color: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
  font-size: var(--text-xs);
}

.warn-list {
  margin: 0;
  padding-left: 18px;
}

.error-bars {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
}

.err-bar-row {
  display: grid;
  grid-template-columns: 160px 1fr 70px;
  align-items: center;
  gap: 10px;
  font-size: var(--text-xs);
}

.err-code {
  color: var(--danger);
}

.err-track {
  height: 6px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-subtle);
  overflow: hidden;
}

.err-fill {
  height: 100%;
  background-color: var(--danger);
}

.err-cnt {
  text-align: right;
  color: var(--text-secondary);
}

.diagnosis-card {
  padding: 12px 14px;
  border-radius: var(--radius-control);
  border: 1px solid var(--danger-border);
  background-color: var(--danger-soft);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.diag-ico {
  color: var(--danger);
}

.diag-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--danger);
}

.diag-summary {
  font-size: var(--text-xs);
  color: var(--text-primary);
}

.diag-steps {
  margin: 0;
  padding-left: 18px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.logs-panel {
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  background-color: var(--bg-app);
  overflow: hidden;
}

.logs-toggle {
  width: 100%;
  padding: 8px 12px;
  border: none;
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
  text-align: left;
}

.logs-toggle:hover {
  color: var(--text-primary);
}

.logs-body {
  max-height: 220px;
  overflow-y: auto;
  padding: 10px 12px;
  font-size: var(--text-xs);
  line-height: 1.6;
}

.log-line {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.log-ts {
  color: var(--text-tertiary);
}

.log-lvl.lvl-INFO {
  color: var(--info);
}

.log-lvl.lvl-WARN {
  color: var(--warning);
}

.log-lvl.lvl-ERROR {
  color: var(--danger);
}

.log-stage {
  color: var(--accent);
}

.log-msg {
  color: var(--text-primary);
}
</style>
