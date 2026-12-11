<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Archive,
  Check,
  CheckCircle2,
  Code2,
  GitCompare,
  Lock,
  MessageSquarePlus,
  PanelRightClose,
  PanelRightOpen,
  Play,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Workflow,
  XCircle,
} from "lucide-vue-next";
import {
  ApiError,
  api,
  type DataConnection,
  type MetadataProfile,
  type PipelineItem,
  type PipelineVersion,
} from "../api/client";
import DagGraph from "../components/DagGraph.vue";
import PipelineStepper from "../components/ui/PipelineStepper.vue";
import UiBadge from "../components/ui/UiBadge.vue";
import UiButton from "../components/ui/UiButton.vue";
import UiCode from "../components/ui/UiCode.vue";
import UiDrawer from "../components/ui/UiDrawer.vue";
import UiEmpty from "../components/ui/UiEmpty.vue";
import UiField from "../components/ui/UiField.vue";
import UiHash from "../components/ui/UiHash.vue";
import UiInput from "../components/ui/UiInput.vue";
import UiKpi from "../components/ui/UiKpi.vue";
import UiSelect from "../components/ui/UiSelect.vue";
import UiSensitivityTag from "../components/ui/UiSensitivityTag.vue";
import UiSkeleton from "../components/ui/UiSkeleton.vue";
import UiStatus from "../components/ui/UiStatus.vue";
import UiTable, { type TableColumn } from "../components/ui/UiTable.vue";
import UiTabs, { type TabItem } from "../components/ui/UiTabs.vue";
import UiTextarea from "../components/ui/UiTextarea.vue";
import UiTime from "../components/ui/UiTime.vue";
import { useAuthStore } from "../stores/auth";
import { useToastStore } from "../stores/toast";
import { formatNumber, formatPercent } from "../utils/format";
import { GATE_RULE_MAP } from "../utils/labels";
import { buildStepsFromSession } from "../utils/stepper";
import { hasAnyRole, hasRole, type ExtendedDesignSession } from "../utils/types";

const auth = useAuthStore();
const toast = useToastStore();
const route = useRoute();
const router = useRouter();

const connections = ref<DataConnection[]>([]);
const profiles = ref<MetadataProfile[]>([]);
const sessions = ref<ExtendedDesignSession[]>([]);
const pipelines = ref<PipelineItem[]>([]);
const versions = ref<PipelineVersion[]>([]);

const currentSession = ref<ExtendedDesignSession | null>(null);
const composerMode = ref(false);
const editableHocon = ref("");
const editingHocon = ref(false);
const activeTab = ref<"dag" | "diff" | "dry_run" | "hocon" | "gate">("dag");

const loading = ref(false);
const busy = ref(false);
const loadError = ref("");

const versionDrawerOpen = ref(false);
const inspectorCollapsed = ref(false);
const rightWidthPct = ref(46);
const workbenchRef = ref<HTMLElement | null>(null);

const form = ref({
  pipeline_name: "order-user-wide-sync",
  user_prompt: "将 MySQL 的 orders 订单表和 users 用户表增量汇总到 Doris 宽表 dws_order_user_wide",
  source_connection_id: 0,
  target_connection_id: 0,
  source_profile_ids: [] as number[],
  target_profile_id: null as number | null,
  schedule_cron: "0 */1 * * *",
});

const cronPresets = [
  { label: "每 15 分钟", value: "*/15 * * * *" },
  { label: "每小时", value: "0 */1 * * *" },
  { label: "每日凌晨 2 点", value: "0 2 * * *" },
];

const clarifyAnswers = ref<Record<string, string>>({});
const selectedPipelineId = ref<number>(0);
const diffFrom = ref(1);
const diffTo = ref(2);
const versionDiffResult = ref<Record<string, any> | null>(null);

const isMaker = computed(() => hasRole(auth.activeRoles, "maker"));
const canPrepare = computed(() => hasAnyRole(auth.activeRoles, ["maker", "operator"]));

const sessionSteps = computed(() => buildStepsFromSession(currentSession.value));

const gateSummary = computed(() => {
  const checks = currentSession.value?.gate_report?.checks || [];
  const passed = checks.filter((c) => c.passed).length;
  const total = checks.length;
  return {
    passed,
    total,
    blocked: total - passed,
    allPassed: Boolean(currentSession.value?.gate_report?.passed),
  };
});

const reviewTabs = computed<TabItem[]>(() => [
  { key: "dag", label: "DAG" },
  { key: "diff", label: "字段映射", badge: currentSession.value?.field_diff?.length || undefined },
  { key: "dry_run", label: "试运行" },
  { key: "hocon", label: "HOCON" },
  {
    key: "gate",
    label: "门禁 8 项",
    badge: gateSummary.value.total
      ? `${gateSummary.value.passed}/${gateSummary.value.total}`
      : undefined,
    tone: gateSummary.value.total
      ? gateSummary.value.allPassed
        ? "success"
        : "danger"
      : "neutral",
  },
]);

const fieldDiffColumns: TableColumn[] = [
  { key: "source", label: "源表.字段" },
  { key: "target", label: "目标字段" },
  { key: "sensitivity_level", label: "敏感等级", width: "110px" },
  { key: "masking", label: "脱敏前后" },
];

const previewColumns = computed<TableColumn[]>(() => {
  const rows = currentSession.value?.dry_run_report?.preview_rows;
  if (!rows || rows.length === 0) return [];
  return Object.keys(rows[0]).map((k) => ({ key: k, label: k }));
});

const rejectedColumns = computed<TableColumn[]>(() => {
  const rows = currentSession.value?.dry_run_report?.sample_rejected;
  if (!rows || rows.length === 0) return [];
  return Object.keys(rows[0]).map((k) => ({ key: k, label: k }));
});

const versionColumns: TableColumn[] = [
  { key: "version_no", label: "版本", width: "76px" },
  { key: "artifact_sha256", label: "SHA256 摘要" },
  { key: "max_sensitivity_level", label: "最高敏感度", width: "110px" },
  { key: "schedule_cron", label: "调度 Cron", width: "130px" },
  { key: "frozen_at", label: "冻结时间", width: "110px" },
  { key: "action", label: "操作", align: "right", width: "120px" },
];

function isMaskRisk(row: { sensitivity_level: string; masking_before: string; masking_after: string }) {
  const highSens =
    row.sensitivity_level.startsWith("L4") || row.sensitivity_level.startsWith("L3");
  if (!highSens) return false;
  const after = (row.masking_after || "").toLowerCase();
  return !after || after === "none" || after === "raw" || after === row.masking_before.toLowerCase();
}

function sessionTitle(s: ExtendedDesignSession): string {
  const planName = s.current_plan?.pipeline_name;
  if (typeof planName === "string" && planName.trim()) return planName;
  return s.user_prompt.length > 26 ? `${s.user_prompt.slice(0, 26)}…` : s.user_prompt;
}

function toggleSourceProfile(id: number) {
  const idx = form.value.source_profile_ids.indexOf(id);
  if (idx > -1) {
    form.value.source_profile_ids.splice(idx, 1);
  } else {
    form.value.source_profile_ids.push(id);
  }
}

function selectSession(s: ExtendedDesignSession) {
  composerMode.value = false;
  currentSession.value = s;
  editingHocon.value = false;
  syncClarifyDefaults(s);
}

function syncClarifyDefaults(s: ExtendedDesignSession | null) {
  clarifyAnswers.value = {};
  for (const q of s?.pending_interrupt?.questions || []) {
    clarifyAnswers.value[q.field] = q.default_value || (q.options[0] ?? "");
  }
}

function openNewDesign() {
  composerMode.value = true;
}

function startDragSplit(e: MouseEvent) {
  e.preventDefault();
  const container = workbenchRef.value;
  if (!container) return;
  const rect = container.getBoundingClientRect();
  const onMove = (moveEv: MouseEvent) => {
    const fromRight = ((rect.right - moveEv.clientX) / rect.width) * 100;
    rightWidthPct.value = Math.min(62, Math.max(32, Math.round(fromRight)));
  };
  const onUp = () => {
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
  };
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

watch(
  () => currentSession.value?.current_hocon,
  (val) => {
    editableHocon.value = val || "";
  },
  { immediate: true }
);

async function loadAll() {
  loading.value = true;
  loadError.value = "";
  const pid = auth.activeProjectId;
  try {
    const [conns, profs, sess, pipes] = await Promise.all([
      api.listConnections(pid),
      api.listProfiles(pid),
      api.listSessions(pid),
      api.listPipelines(pid),
    ]);
    connections.value = conns;
    profiles.value = profs;
    sessions.value = sess as ExtendedDesignSession[];
    pipelines.value = pipes;

    if (!form.value.source_connection_id && conns.length > 0) {
      form.value.source_connection_id = conns[0].id;
      form.value.target_connection_id = conns[conns.length > 1 ? 1 : 0].id;
    }

    const qSessionId = Number(route.query.session || 0);
    if (qSessionId && sess.some((s) => s.id === qSessionId)) {
      currentSession.value = sess.find((s) => s.id === qSessionId) || null;
      composerMode.value = false;
    } else if (!currentSession.value && sess.length > 0) {
      currentSession.value = sess[0];
      composerMode.value = false;
    } else if (currentSession.value) {
      currentSession.value = sess.find((s) => s.id === currentSession.value!.id) || sess[0] || null;
    } else {
      composerMode.value = true;
    }
    syncClarifyDefaults(currentSession.value);

    if (pipes.length > 0) {
      if (!selectedPipelineId.value || !pipes.some((p) => p.id === selectedPipelineId.value)) {
        selectedPipelineId.value = pipes[0].id;
      }
      versions.value = await api.listVersions(pid, selectedPipelineId.value);
      if (versions.value.length >= 2) {
        diffFrom.value = versions.value[versions.value.length - 1].version_no;
        diffTo.value = versions.value[0].version_no;
      }
    } else {
      selectedPipelineId.value = 0;
      versions.value = [];
    }
  } catch (err) {
    loadError.value = err instanceof ApiError ? err.detail : String(err);
    toast.error(err, "加载 Pipeline Studio 数据失败");
  } finally {
    loading.value = false;
  }
}

async function handleStart() {
  busy.value = true;
  try {
    const ds = await api.startSession(auth.activeProjectId, {
      ...form.value,
      source_profile_ids: form.value.source_profile_ids,
      target_profile_id: form.value.target_profile_id,
    });
    currentSession.value = ds;
    composerMode.value = false;
    syncClarifyDefaults(ds);
    if (ds.status === "interrupted") {
      toast.warning("LangGraph 触发参数澄清", "请在对话流中确认缺失参数后继续生成");
    } else {
      toast.success("方案生成与静态门禁完成", ds.dry_run_report?.summary || "");
    }
    await loadAll();
  } catch (err) {
    toast.error(err, "发起编排失败");
  } finally {
    busy.value = false;
  }
}

async function handleResume() {
  if (!currentSession.value) return;
  busy.value = true;
  try {
    const answersPayload: Record<string, unknown> = { ...clarifyAnswers.value };
    if (typeof answersPayload.primary_keys === "string") {
      answersPayload.primary_keys = answersPayload.primary_keys
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    }
    currentSession.value = await api.resumeSession(
      auth.activeProjectId,
      currentSession.value.id,
      answersPayload
    );
    syncClarifyDefaults(currentSession.value);
    toast.success("已从 Checkpoint 恢复", "已完成 8 项门禁校验与试运行");
    await loadAll();
  } catch (err) {
    toast.error(err, "恢复会话失败");
  } finally {
    busy.value = false;
  }
}

async function handleValidateHocon() {
  if (!currentSession.value) return;
  busy.value = true;
  try {
    currentSession.value = await api.validateSession(
      auth.activeProjectId,
      currentSession.value.id,
      {
        etl_plan: currentSession.value.current_plan || undefined,
        hocon_config: editableHocon.value,
      }
    );
    editingHocon.value = false;
    toast.success("HOCON 已通过 8 项确定性门禁", "已完成零副作用试运行");
    await loadAll();
  } catch (err) {
    toast.error(err, "静态门禁校验未通过");
    await loadAll();
  } finally {
    busy.value = false;
  }
}

async function handleFreeze() {
  if (!currentSession.value) return;
  busy.value = true;
  try {
    const ver = await api.freezeSession(auth.activeProjectId, currentSession.value.id, {
      schedule_cron: form.value.schedule_cron,
    });
    selectedPipelineId.value = ver.pipeline_id;
    toast.success(
      `已冻结不可变版本 v${ver.version_no}`,
      `Cron: ${ver.schedule_cron} · SHA256: ${ver.artifact_sha256.slice(0, 12)}…`
    );
    await loadAll();
    versionDrawerOpen.value = true;
  } catch (err) {
    toast.error(err, "冻结版本失败");
  } finally {
    busy.value = false;
  }
}

async function handleCreatePrep(versionId: number) {
  busy.value = true;
  try {
    const prep = await api.createPreparation(auth.activeProjectId, versionId);
    toast.success(`已提交 Prepare 准备单 #${prep.id}`, `风险等级 ${prep.risk_level} · 正在跳转审批队列`);
    versionDrawerOpen.value = false;
    window.setTimeout(() => {
      router.push({ path: "/operations", query: { tab: "approvals", prep: String(prep.id) } });
    }, 350);
  } catch (err) {
    toast.error(err, "提交 Prepare 失败");
  } finally {
    busy.value = false;
  }
}

async function handleLoadVersions(pipeId: number) {
  selectedPipelineId.value = pipeId;
  versionDiffResult.value = null;
  versions.value = await api.listVersions(auth.activeProjectId, pipeId);
}

async function handleDiff() {
  if (!selectedPipelineId.value) return;
  try {
    versionDiffResult.value = await api.diffVersions(
      auth.activeProjectId,
      selectedPipelineId.value,
      diffFrom.value,
      diffTo.value
    );
  } catch (err) {
    toast.error(err, "版本 Diff 对比失败");
  }
}

onMounted(loadAll);
watch(() => auth.activeProjectId, loadAll);
</script>

<template>
  <div class="studio-page">
    <header class="page-header">
      <div>
        <h1 class="page-title">Pipeline Studio</h1>
        <p class="page-subtitle">
          LangGraph 自然语言编排 · 8 项确定性静态门禁 · 脱敏试运行与 SHA256 不可变版本冻结
        </p>
      </div>
      <div class="page-actions">
        <UiButton
          variant="secondary"
          size="sm"
          :icon="Archive"
          @click="versionDrawerOpen = true"
        >
          版本库 ({{ versions.length }})
        </UiButton>
        <UiButton
          v-if="currentSession?.current_plan"
          variant="secondary"
          size="sm"
          :icon="inspectorCollapsed ? PanelRightOpen : PanelRightClose"
          @click="inspectorCollapsed = !inspectorCollapsed"
        >
          {{ inspectorCollapsed ? "展开审查区" : "收起审查区" }}
        </UiButton>
        <UiButton variant="primary" size="sm" :icon="MessageSquarePlus" @click="openNewDesign">
          新建设计
        </UiButton>
      </div>
    </header>

    <UiSkeleton v-if="loading && sessions.length === 0 && profiles.length === 0" variant="panel" />

    <UiEmpty
      v-else-if="loadError && sessions.length === 0"
      :icon="ShieldAlert"
      title="加载 Studio 工作台失败"
      :description="loadError"
    >
      <template #action>
        <UiButton variant="primary" size="sm" @click="loadAll">重试</UiButton>
      </template>
    </UiEmpty>

    <div v-else ref="workbenchRef" class="studio-workbench">
      <!-- Left Column: Sessions -->
      <aside class="studio-sessions">
        <div class="pane-head">
          <span class="pane-title">设计会话 ({{ sessions.length }})</span>
          <UiButton variant="ghost" size="sm" :icon="MessageSquarePlus" @click="openNewDesign">
            新建
          </UiButton>
        </div>

        <UiEmpty
          v-if="sessions.length === 0"
          compact
          :icon="Workflow"
          title="还没有设计会话"
          description="在右侧填写需求发起 LangGraph 编排。"
        />

        <div v-else class="session-list">
          <button
            v-for="s in sessions"
            :key="s.id"
            type="button"
            class="session-item"
            :class="{ 'is-selected': !composerMode && currentSession?.id === s.id }"
            @click="selectSession(s)"
          >
            <div class="sess-top">
              <span class="sess-name">{{ sessionTitle(s) }}</span>
              <span class="sess-id mono">#{{ s.id }}</span>
            </div>
            <div class="sess-bottom">
              <UiStatus :status="s.status" />
              <UiTime :value="s.updated_at || s.created_at" />
            </div>
          </button>
        </div>
      </aside>

      <!-- Center Column: Composer OR Conversation -->
      <section class="studio-center">
        <!-- New Design Form -->
        <div v-if="composerMode || !currentSession" class="center-card">
          <div class="center-head">
            <div>
              <h2 class="center-title">新建 ETL 流水线设计</h2>
              <p class="muted">基于已脱敏探查的元数据 Profile，生成零明文、隔离发布的执行方案</p>
            </div>
            <UiButton v-if="currentSession" variant="ghost" size="sm" @click="composerMode = false">
              返回当前会话 #{{ currentSession.id }}
            </UiButton>
          </div>

          <div class="composer-body stack">
            <div class="grid-2">
              <UiField label="流水线名称" required>
                <UiInput v-model="form.pipeline_name" placeholder="order-user-wide-sync" mono />
              </UiField>
              <UiField label="调度策略 Cron" required>
                <UiInput v-model="form.schedule_cron" placeholder="0 */1 * * *" mono />
              </UiField>
            </div>

            <div class="chip-row">
              <span class="tertiary">常用调度：</span>
              <button
                v-for="preset in cronPresets"
                :key="preset.value"
                type="button"
                class="chip-btn"
                :class="{ 'is-selected': form.schedule_cron === preset.value }"
                @click="form.schedule_cron = preset.value"
              >
                {{ preset.label }}
              </button>
            </div>

            <UiField label="自然语言集成需求" required>
              <UiTextarea
                v-model="form.user_prompt"
                :rows="4"
                placeholder="描述源表关联条件、过滤水位线、目标宽表名及脱敏/清洗要求…"
              />
            </UiField>

            <div class="grid-2">
              <UiField label="源端连接">
                <UiSelect v-model="form.source_connection_id">
                  <option v-for="c in connections" :key="c.id" :value="c.id">
                    {{ c.name }} ({{ c.source_type }})
                  </option>
                </UiSelect>
              </UiField>
              <UiField label="目标端连接">
                <UiSelect v-model="form.target_connection_id">
                  <option v-for="c in connections" :key="c.id" :value="c.id">
                    {{ c.name }} ({{ c.source_type }})
                  </option>
                </UiSelect>
              </UiField>
            </div>

            <UiField label="源端元数据 Profiles（多选）" required>
              <div v-if="profiles.length === 0" class="tertiary">
                当前项目暂无元数据 Profile，请先到「数据源」页拉取资产并探查。
              </div>
              <div v-else class="chip-row">
                <button
                  v-for="p in profiles"
                  :key="p.id"
                  type="button"
                  class="chip-btn"
                  :class="{ 'is-selected': form.source_profile_ids.includes(p.id) }"
                  @click="toggleSourceProfile(p.id)"
                >
                  <Check v-if="form.source_profile_ids.includes(p.id)" :size="12" />
                  <span class="mono">#{{ p.id }}</span>
                  <span>{{ p.asset_name }}</span>
                </button>
              </div>
            </UiField>

            <UiField label="目标端元数据 Profile（可选）">
              <UiSelect
                :model-value="form.target_profile_id ?? ''"
                @update:model-value="form.target_profile_id = $event ? Number($event) : null"
              >
                <option value="">不指定（仅源端推导）</option>
                <option v-for="p in profiles" :key="p.id" :value="p.id">
                  #{{ p.id }} {{ p.asset_name }}
                </option>
              </UiSelect>
            </UiField>
          </div>

          <div class="center-footer">
            <UiButton
              variant="primary"
              :icon="Sparkles"
              :loading="busy"
              :disabled="!isMaker || form.source_profile_ids.length === 0"
              :disabled-reason="
                !isMaker
                  ? '需要 maker 角色才能发起 LangGraph 设计会话'
                  : '请至少选择一个源端元数据 Profile'
              "
              @click="handleStart"
            >
              {{ busy ? "LangGraph 编排中…" : "发起 LangGraph 生成" }}
            </UiButton>
          </div>
        </div>

        <!-- Active Session Conversation Stream -->
        <div v-else class="center-card">
          <div class="center-head">
            <div class="head-meta">
              <div class="row">
                <h2 class="center-title">Session #{{ currentSession.id }}</h2>
                <UiStatus :status="currentSession.status" show-raw />
              </div>
              <div class="row" style="margin-top: 4px">
                <UiHash :value="currentSession.thread_id" prefix="Thread" />
                <UiBadge v-if="currentSession.repair_history.length" tone="warning" class="tabular">
                  自动修复 {{ currentSession.repair_history.length }} 轮
                </UiBadge>
              </div>
            </div>
          </div>

          <div class="chat-stream">
            <div
              v-for="m in currentSession.messages"
              :key="m.id"
              class="chat-msg"
              :class="m.role === 'user' ? 'is-user' : 'is-assistant'"
            >
              <div class="msg-meta">
                <span class="msg-role">{{ m.role === "user" ? "数据工程师" : "ETL-Agent" }}</span>
                <UiTime :value="m.created_at" />
              </div>
              <div class="msg-bubble">{{ m.content }}</div>
            </div>

            <!-- Inline LangGraph Interrupt Clarification Card -->
            <div
              v-if="currentSession.status === 'interrupted' && currentSession.pending_interrupt?.questions"
              class="clarify-card"
            >
              <div class="clarify-head">
                <ShieldAlert :size="16" class="clarify-ico" />
                <div>
                  <div class="clarify-title">需要你确认关键治理参数</div>
                  <div class="muted">
                    {{ currentSession.pending_interrupt.reason || "LangGraph 已挂起在 PostgreSQL Checkpoint，确认后恢复执行" }}
                  </div>
                </div>
              </div>

              <div class="clarify-questions">
                <div
                  v-for="q in currentSession.pending_interrupt.questions"
                  :key="q.field"
                  class="clarify-q"
                >
                  <div class="q-label">{{ q.question }}</div>
                  <div v-if="q.options?.length" class="chip-row">
                    <button
                      v-for="opt in q.options"
                      :key="opt"
                      type="button"
                      class="chip-btn"
                      :class="{ 'is-selected': clarifyAnswers[q.field] === opt }"
                      @click="clarifyAnswers[q.field] = opt"
                    >
                      <Check v-if="clarifyAnswers[q.field] === opt" :size="12" />
                      <span>{{ opt }}</span>
                    </button>
                  </div>
                  <UiInput v-else v-model="clarifyAnswers[q.field]" placeholder="输入确认值" />
                </div>
              </div>

              <div class="clarify-actions">
                <UiButton
                  variant="primary"
                  size="sm"
                  :icon="Play"
                  :loading="busy"
                  :disabled="!isMaker"
                  disabled-reason="需要 maker 角色才能提交澄清并恢复会话"
                  @click="handleResume"
                >
                  继续生成
                </UiButton>
              </div>
            </div>
          </div>

          <div class="center-sticky-bottom">
            <PipelineStepper :steps="sessionSteps" compact />
            <div class="freeze-row">
              <span class="muted">
                {{
                  currentSession.dry_run_report?.executed
                    ? currentSession.dry_run_report.summary
                    : "需通过 8 项确定性静态门禁后方可冻结"
                }}
              </span>
              <UiButton
                variant="primary"
                size="sm"
                :icon="Lock"
                :loading="busy"
                :disabled="!isMaker || !currentSession.gate_report?.passed"
                :disabled-reason="
                  !isMaker
                    ? '需要 maker 角色才能冻结版本'
                    : '8 项确定性静态门禁全部通过后才允许冻结'
                "
                @click="handleFreeze"
              >
                冻结为不可变版本
              </UiButton>
            </div>
          </div>
        </div>
      </section>

      <!-- Drag Handle + Right Column: Plan Review -->
      <template v-if="currentSession?.current_plan && !inspectorCollapsed">
        <div
          class="drag-handle"
          role="separator"
          aria-orientation="vertical"
          aria-label="拖拽调整审查区宽度"
          @mousedown="startDragSplit"
        />

        <aside class="studio-inspector" :style="{ flexBasis: `${rightWidthPct}%` }">
          <UiTabs v-model="activeTab" :tabs="reviewTabs" />

          <div class="inspector-body">
            <!-- DAG Tab -->
            <DagGraph
              v-if="activeTab === 'dag'"
              :nodes="currentSession.current_plan.dag_nodes || []"
              :edges="currentSession.current_plan.dag_edges || []"
            />

            <!-- Field Mapping Tab -->
            <UiTable
              v-else-if="activeTab === 'diff'"
              :columns="fieldDiffColumns"
              :rows="currentSession.field_diff"
              row-key="target_column"
              dense
            >
              <template #cell-source="{ row }">
                <div class="mono">{{ row.source_table }}.{{ row.source_column }}</div>
                <div class="tertiary mono">{{ row.source_type }}</div>
              </template>
              <template #cell-target="{ row }">
                <div class="mono strong-cell">{{ row.target_column }}</div>
                <div class="tertiary mono">{{ row.target_type }}</div>
              </template>
              <template #cell-sensitivity_level="{ value }">
                <UiSensitivityTag :level="String(value)" />
              </template>
              <template #cell-masking="{ row }">
                <div class="mask-flow">
                  <span class="mono muted">{{ row.masking_before }}</span>
                  <span class="tertiary">→</span>
                  <UiBadge v-if="isMaskRisk(row)" tone="danger">
                    未脱敏直出(风险)
                  </UiBadge>
                  <UiBadge v-else tone="success" mono>{{ row.masking_after }}</UiBadge>
                </div>
              </template>
            </UiTable>

            <!-- Dry-Run Tab -->
            <div v-else-if="activeTab === 'dry_run'" class="stack">
              <template v-if="currentSession.dry_run_report">
                <div class="dry-kpi-grid">
                  <UiKpi
                    label="抽检行数"
                    :value="formatNumber(currentSession.dry_run_report.sample_rows_checked)"
                  />
                  <UiKpi
                    label="有效行"
                    :value="formatNumber(currentSession.dry_run_report.valid_rows)"
                    tone="success"
                  />
                  <UiKpi
                    label="拦截行"
                    :value="formatNumber(currentSession.dry_run_report.rejected_rows)"
                    :tone="currentSession.dry_run_report.rejected_rows > 0 ? 'warning' : 'neutral'"
                  />
                  <UiKpi
                    label="拒绝率"
                    :value="formatPercent(currentSession.dry_run_report.reject_ratio, 1)"
                    :tone="currentSession.dry_run_report.reject_ratio > 0.2 ? 'danger' : 'neutral'"
                  />
                </div>

                <div v-if="currentSession.dry_run_report.warnings?.length" class="inline-warn">
                  {{ currentSession.dry_run_report.warnings.join("；") }}
                </div>

                <div>
                  <div class="sub-label">脱敏转换后输出预览（前 5 条 · 零外部副作用）</div>
                  <UiTable
                    v-if="previewColumns.length"
                    :columns="previewColumns"
                    :rows="currentSession.dry_run_report.preview_rows"
                    dense
                    max-height="220px"
                  />
                  <UiEmpty v-else compact title="暂无预览输出行" />
                </div>

                <div v-if="currentSession.dry_run_report.sample_rejected?.length">
                  <div class="sub-label">质量契约拦截样本</div>
                  <UiTable
                    :columns="rejectedColumns"
                    :rows="currentSession.dry_run_report.sample_rejected"
                    dense
                    max-height="200px"
                  />
                </div>
              </template>
              <UiEmpty
                v-else
                compact
                title="尚未执行试运行"
                description="通过 8 项确定性静态门禁后将自动触发零副作用试运行。"
              />
            </div>

            <!-- HOCON Tab -->
            <div v-else-if="activeTab === 'hocon'" class="stack">
              <div class="row-between">
                <span class="muted">若写入明文凭据或直写正式表，提交校验将被静态门禁阻断</span>
                <div class="row">
                  <UiButton
                    size="sm"
                    variant="secondary"
                    :icon="Code2"
                    @click="editingHocon = !editingHocon"
                  >
                    {{ editingHocon ? "只读高亮视图" : "编辑 HOCON" }}
                  </UiButton>
                  <UiButton
                    size="sm"
                    variant="primary"
                    :loading="busy"
                    :disabled="!isMaker"
                    disabled-reason="需要 maker 角色才能重新执行静态门禁校验"
                    @click="handleValidateHocon"
                  >
                    重新校验
                  </UiButton>
                </div>
              </div>

              <UiTextarea
                v-if="editingHocon"
                v-model="editableHocon"
                :rows="18"
                mono
                aria-label="编辑 HOCON 配置"
              />
              <UiCode
                v-else
                title="SeaTunnel Job Config"
                language="hocon"
                :code="editableHocon"
                max-height="460px"
              />
            </div>

            <!-- Gate 8 Checks Tab -->
            <div v-else class="stack">
              <div class="gate-summary" :class="gateSummary.allPassed ? 'is-ok' : 'is-bad'">
                <ShieldCheck v-if="gateSummary.allPassed" :size="16" />
                <ShieldAlert v-else :size="16" />
                <span class="tabular">
                  {{
                    gateSummary.allPassed
                      ? `${gateSummary.passed}/${gateSummary.total} 项门禁全部通过`
                      : `${gateSummary.blocked} 项阻断（${gateSummary.passed}/${gateSummary.total} 通过）`
                  }}
                </span>
              </div>

              <div class="gate-list">
                <div
                  v-for="c in currentSession.gate_report?.checks || []"
                  :key="c.rule_code"
                  class="gate-row"
                  :class="{ 'is-failed': !c.passed }"
                >
                  <CheckCircle2 v-if="c.passed" :size="16" class="gate-ico ok" />
                  <XCircle v-else :size="16" class="gate-ico bad" />
                  <div class="gate-content">
                    <div class="gate-top">
                      <span class="gate-name">
                        {{ GATE_RULE_MAP[c.rule_code]?.title || c.rule_code }}
                      </span>
                      <code class="gate-code">{{ c.rule_code }}</code>
                    </div>
                    <div class="gate-msg">{{ c.message }}</div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </aside>
      </template>
    </div>

    <!-- Version Repository Drawer -->
    <UiDrawer
      :open="versionDrawerOpen"
      title="不可变版本库与双版本 Diff"
      subtitle="查看冻结版本 SHA256 摘要、对比字段与 HOCON 变更，或发起 Prepare 审批"
      width="740px"
      @close="versionDrawerOpen = false"
    >
      <div class="stack">
        <div v-if="pipelines.length" class="version-toolbar">
          <UiSelect
            size="sm"
            aria-label="选择流水线"
            :model-value="selectedPipelineId"
            style="min-width: 210px"
            @update:model-value="handleLoadVersions(Number($event))"
          >
            <option v-for="p in pipelines" :key="p.id" :value="p.id">
              {{ p.name }} (最新 v{{ p.latest_version_no }})
            </option>
          </UiSelect>
          <div class="row">
            <UiInput v-model="diffFrom" type="number" min="1" style="width: 68px" aria-label="对比源版本" />
            <span class="tertiary">vs</span>
            <UiInput v-model="diffTo" type="number" min="1" style="width: 68px" aria-label="对比目标版本" />
            <UiButton size="sm" variant="secondary" :icon="GitCompare" @click="handleDiff">
              对比 Diff
            </UiButton>
          </div>
        </div>

        <UiEmpty
          v-if="versions.length === 0"
          compact
          :icon="Archive"
          title="暂无已冻结版本"
          description="通过 8 项静态门禁后，在会话底部点击「冻结为不可变版本」。"
        />

        <UiTable v-else :columns="versionColumns" :rows="versions" row-key="id" dense>
          <template #cell-version_no="{ value }">
            <UiBadge tone="accent" mono>v{{ value }}</UiBadge>
          </template>
          <template #cell-artifact_sha256="{ value }">
            <UiHash :value="String(value)" />
          </template>
          <template #cell-max_sensitivity_level="{ value }">
            <UiSensitivityTag :level="String(value)" />
          </template>
          <template #cell-schedule_cron="{ value }">
            <code class="mono muted">{{ value }}</code>
          </template>
          <template #cell-frozen_at="{ value }">
            <UiTime :value="String(value)" />
          </template>
          <template #cell-action="{ row }">
            <UiButton
              size="sm"
              variant="primary"
              :loading="busy"
              :disabled="!canPrepare"
              disabled-reason="需要 maker 或 operator 角色才能提交 Prepare 审批"
              @click="handleCreatePrep(row.id)"
            >
              提交审批
            </UiButton>
          </template>
        </UiTable>

        <div v-if="versionDiffResult" class="stack">
          <div class="row">
            <UiBadge tone="info" mono>
              v{{ versionDiffResult.from_version_no }} → v{{ versionDiffResult.to_version_no }}
            </UiBadge>
            <UiBadge v-for="f in versionDiffResult.added_fields || []" :key="`add-${f}`" tone="success" mono>
              + {{ f }}
            </UiBadge>
            <UiBadge v-for="f in versionDiffResult.removed_fields || []" :key="`del-${f}`" tone="danger" mono>
              − {{ f }}
            </UiBadge>
            <UiBadge :tone="versionDiffResult.quality_contract_changed ? 'warning' : 'neutral'">
              质量契约变更：{{ versionDiffResult.quality_contract_changed ? "是" : "否" }}
            </UiBadge>
          </div>

          <div v-if="versionDiffResult.changed_fields?.length" class="stack-sm">
            <div class="sub-label">字段属性变更 (~)</div>
            <UiTable
              :columns="[
                { key: 'target_column', label: '字段' },
                { key: 'before', label: '变更前' },
                { key: 'after', label: '变更后' },
              ]"
              :rows="versionDiffResult.changed_fields"
              row-key="target_column"
              dense
            >
              <template #cell-target_column="{ value }">
                <span class="mono strong-cell">~ {{ value }}</span>
              </template>
              <template #cell-before="{ value }">
                <code class="mono muted">{{ JSON.stringify(value) }}</code>
              </template>
              <template #cell-after="{ value }">
                <code class="mono">{{ JSON.stringify(value) }}</code>
              </template>
            </UiTable>
          </div>

          <UiCode
            title="HOCON Unified Diff"
            language="diff"
            :lines="versionDiffResult.hocon_unified_diff || []"
            max-height="300px"
          />
        </div>
      </div>
    </UiDrawer>
  </div>
</template>

<style scoped>
.studio-workbench {
  display: flex;
  align-items: stretch;
  gap: var(--space-3);
  min-height: 680px;
}

.studio-sessions {
  width: 280px;
  flex-shrink: 0;
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  padding: var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}

.pane-title {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
}

.session-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  overflow-y: auto;
  max-height: 620px;
}

.session-item {
  width: 100%;
  padding: 9px 10px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  background: transparent;
  cursor: pointer;
  text-align: left;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.session-item:hover {
  background-color: var(--bg-subtle);
}

.session-item.is-selected {
  background-color: var(--accent-soft);
  border-color: var(--accent-border);
}

.sess-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.sess-name {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sess-id {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.sess-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.studio-center {
  flex: 1;
  min-width: 0;
  display: flex;
}

.center-card {
  width: 100%;
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.center-head {
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
}

.center-title {
  font-size: var(--text-md);
  font-weight: 600;
}

.composer-body {
  padding: var(--space-4) var(--space-5);
  flex: 1;
  overflow-y: auto;
}

.center-footer {
  padding: var(--space-3) var(--space-5);
  border-top: 1px solid var(--border);
  background-color: var(--bg-subtle);
  display: flex;
  justify-content: flex-end;
}

.chip-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.chip-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: border-color var(--dur-ui) var(--ease-ui), background-color var(--dur-ui) var(--ease-ui);
}

.chip-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.chip-btn.is-selected {
  background-color: var(--accent-soft);
  border-color: var(--accent-border);
  color: var(--accent);
  font-weight: 500;
}

.chat-stream {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-4) var(--space-5);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  max-height: 460px;
}

.chat-msg {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-width: 88%;
}

.chat-msg.is-user {
  align-self: flex-end;
  align-items: flex-end;
}

.chat-msg.is-assistant {
  align-self: flex-start;
  align-items: flex-start;
}

.msg-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.msg-role {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
  font-weight: 500;
}

.msg-bubble {
  padding: 9px 12px;
  border-radius: var(--radius-card);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  font-size: var(--text-sm);
  white-space: pre-wrap;
  word-break: break-word;
}

.chat-msg.is-user .msg-bubble {
  background-color: var(--accent-soft);
  border-color: var(--accent-border);
}

.clarify-card {
  margin-top: 4px;
  padding: var(--space-4);
  border-radius: var(--radius-card);
  border: 1px solid var(--warning-border);
  background-color: var(--warning-soft);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.clarify-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.clarify-ico {
  color: var(--warning);
  flex-shrink: 0;
  margin-top: 2px;
}

.clarify-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.clarify-questions {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.clarify-q {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.q-label {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-primary);
}

.clarify-actions {
  display: flex;
  justify-content: flex-end;
}

.center-sticky-bottom {
  padding: var(--space-3) var(--space-5);
  border-top: 1px solid var(--border);
  background-color: var(--bg-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.freeze-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.drag-handle {
  width: 6px;
  cursor: col-resize;
  border-radius: 3px;
  transition: background-color var(--dur-ui) var(--ease-ui);
}

.drag-handle:hover {
  background-color: var(--accent-border);
}

.studio-inspector {
  min-width: 360px;
  flex-shrink: 0;
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.inspector-body {
  padding: var(--space-4);
  overflow-y: auto;
  flex: 1;
}

.dry-kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
}

.inline-warn {
  padding: 9px 12px;
  border-radius: var(--radius-control);
  background-color: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
  font-size: var(--text-xs);
}

.sub-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.mask-flow {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.strong-cell {
  font-weight: 600;
}

.gate-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  font-size: var(--text-sm);
  font-weight: 600;
}

.gate-summary.is-ok {
  background-color: var(--success-soft);
  border: 1px solid var(--success-border);
  color: var(--success);
}

.gate-summary.is-bad {
  background-color: var(--danger-soft);
  border: 1px solid var(--danger-border);
  color: var(--danger);
}

.gate-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.gate-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
}

.gate-row.is-failed {
  border-color: var(--danger-border);
  background-color: var(--danger-soft);
}

.gate-ico {
  margin-top: 2px;
  flex-shrink: 0;
}

.gate-ico.ok {
  color: var(--success);
}

.gate-ico.bad {
  color: var(--danger);
}

.gate-content {
  flex: 1;
  min-width: 0;
}

.gate-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.gate-name {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.gate-code {
  font-family: var(--font-mono);
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.gate-msg {
  margin-top: 3px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.version-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

@media (max-width: 1200px) {
  .studio-workbench {
    flex-wrap: wrap;
  }
  .studio-sessions {
    width: 240px;
  }
  .drag-handle {
    display: none;
  }
  .studio-inspector {
    flex-basis: 100% !important;
    min-width: 0;
  }
}

@media (max-width: 900px) {
  .studio-sessions {
    width: 100%;
  }
  .dry-kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
