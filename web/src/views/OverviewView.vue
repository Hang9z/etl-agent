<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  Activity,
  AlertTriangle,
  Database,
  GitBranch,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  UserPlus,
  Workflow,
} from "lucide-vue-next";
import {
  ApiError,
  api,
  type ProjectMember,
  type ProjectOverview,
  type UserBrief,
} from "../api/client";
import { useAuthStore } from "../stores/auth";
import { useToastStore } from "../stores/toast";
import { formatNumber, formatPercent } from "../utils/format";
import { getRoleMeta } from "../utils/labels";
import { hasAnyRole } from "../utils/types";
import UiBadge from "../components/ui/UiBadge.vue";
import UiButton from "../components/ui/UiButton.vue";
import UiCard from "../components/ui/UiCard.vue";
import UiDialog from "../components/ui/UiDialog.vue";
import UiEmpty from "../components/ui/UiEmpty.vue";
import UiField from "../components/ui/UiField.vue";
import UiHash from "../components/ui/UiHash.vue";
import UiInput from "../components/ui/UiInput.vue";
import UiKpi from "../components/ui/UiKpi.vue";
import UiRiskTag from "../components/ui/UiRiskTag.vue";
import UiSelect from "../components/ui/UiSelect.vue";
import UiSkeleton from "../components/ui/UiSkeleton.vue";
import UiStatus from "../components/ui/UiStatus.vue";
import UiTime from "../components/ui/UiTime.vue";

const auth = useAuthStore();
const toast = useToastStore();
const router = useRouter();

const overview = ref<ProjectOverview | null>(null);
const ledgerHeadHash = ref<string>("");
const members = ref<ProjectMember[]>([]);
const allUsers = ref<UserBrief[]>([]);
const loading = ref(false);
const busy = ref(false);
const loadError = ref("");

const showCreateDialog = ref(false);
const sodNotice = ref("");
const removeTarget = ref<ProjectMember | null>(null);

const newProject = ref({
  code: "",
  name: "",
  environment: "prod",
  description: "",
});

const assignForm = ref({
  user_id: 0,
  role: "data_checker",
});

const canManageMembers = computed(() => hasAnyRole(auth.activeRoles, ["maker", "operator"]));

const roleOrder = ["maker", "data_checker", "security_checker", "operator", "auditor"];

const roleChoices = roleOrder.map((r) => ({
  value: r,
  label: `${getRoleMeta(r).label} (${r})`,
}));

const groupedMembers = computed(() => {
  return roleOrder.map((role) => ({
    role,
    meta: getRoleMeta(role),
    list: members.value.filter((m) => m.role === role),
  }));
});

interface ActivityItem {
  key: string;
  kind: "prep" | "run";
  id: number;
  pipelineId: number;
  status: string;
  riskLevel?: string;
  validRows?: number;
  rejectedRows?: number;
  createdAt: string;
}

const recentActivities = computed<ActivityItem[]>(() => {
  if (!overview.value) return [];
  const list: ActivityItem[] = [];
  for (const p of overview.value.recent_preparations || []) {
    list.push({
      key: `prep-${p.id}`,
      kind: "prep",
      id: Number(p.id),
      pipelineId: Number(p.pipeline_id),
      status: String(p.status),
      riskLevel: String(p.risk_level || ""),
      createdAt: String(p.created_at || ""),
    });
  }
  for (const r of overview.value.recent_runs || []) {
    list.push({
      key: `run-${r.id}`,
      kind: "run",
      id: Number(r.id),
      pipelineId: Number(r.pipeline_id),
      status: String(r.status),
      validRows: Number(r.valid_rows ?? 0),
      rejectedRows: Number(r.rejected_rows ?? 0),
      createdAt: String(r.created_at || ""),
    });
  }
  return list.sort((a, b) => (b.createdAt > a.createdAt ? 1 : -1)).slice(0, 10);
});

const sourceEntries = computed(() => {
  if (!overview.value) return [];
  const dist = overview.value.source_type_distribution || {};
  const total = Math.max(1, overview.value.connection_count);
  return Object.entries(dist)
    .map(([type, count]) => ({
      type,
      count,
      pct: Math.round((count / total) * 100),
    }))
    .sort((a, b) => b.count - a.count);
});

async function loadOverview() {
  loading.value = true;
  loadError.value = "";
  const pid = auth.activeProjectId;
  try {
    const [ov, mems, users, verify] = await Promise.all([
      api.getOverview(pid),
      api.listMembers(pid),
      api.listUsers(),
      api.verifyLedger(pid).catch(() => null),
    ]);
    overview.value = ov;
    members.value = mems;
    allUsers.value = users;
    ledgerHeadHash.value = verify?.head_hash || "";
    if (!assignForm.value.user_id && users.length > 0) {
      assignForm.value.user_id = users[0].id;
    }
  } catch (err) {
    loadError.value = err instanceof ApiError ? err.detail : String(err);
    toast.error(err, "加载总览数据失败");
  } finally {
    loading.value = false;
  }
}

async function handleCreateProject() {
  busy.value = true;
  try {
    const created = await api.createProject(newProject.value);
    await auth.hydrate();
    auth.selectProject(created.id);
    newProject.value = { code: "", name: "", environment: "prod", description: "" };
    showCreateDialog.value = false;
    toast.success(`已创建隔离项目「${created.name}」`, `环境: ${created.environment.toUpperCase()}`);
    await loadOverview();
  } catch (err) {
    toast.error(err, "创建项目失败");
  } finally {
    busy.value = false;
  }
}

async function handleAssignMember() {
  if (!assignForm.value.user_id) return;
  sodNotice.value = "";
  busy.value = true;
  try {
    const added = await api.assignMember(
      auth.activeProjectId,
      assignForm.value.user_id,
      assignForm.value.role
    );
    toast.success(`已为 ${added.display_name} 分配角色 ${getRoleMeta(added.role).label}`);
    if (added.separation_notice) {
      sodNotice.value = added.separation_notice;
    }
    await auth.hydrate();
    await loadOverview();
  } catch (err) {
    toast.error(err, "分配角色失败");
  } finally {
    busy.value = false;
  }
}

async function confirmRemoveMember() {
  if (!removeTarget.value) return;
  const target = removeTarget.value;
  busy.value = true;
  try {
    await api.removeMember(auth.activeProjectId, target.id);
    toast.success(`已移除成员绑定：${target.display_name} (${target.role})`);
    removeTarget.value = null;
    await auth.hydrate();
    await loadOverview();
  } catch (err) {
    toast.error(err, "移除成员失败");
  } finally {
    busy.value = false;
  }
}

function goActivity(item: ActivityItem) {
  if (item.kind === "prep") {
    router.push({ path: "/operations", query: { tab: "approvals", prep: String(item.id) } });
  } else {
    router.push({ path: "/operations", query: { tab: "runs", run: String(item.id) } });
  }
}

onMounted(loadOverview);
watch(() => auth.activeProjectId, loadOverview);
</script>

<template>
  <div class="stack">
    <header class="page-header">
      <div>
        <h1 class="page-title">总览工作台</h1>
        <p class="page-subtitle">
          受管数据源、不可变 Pipeline 版本、四眼职责分离配置与证据链健康态势
        </p>
      </div>
      <div class="page-actions">
        <UiButton variant="secondary" size="sm" :icon="Plus" @click="showCreateDialog = true">
          新建项目
        </UiButton>
        <UiButton variant="secondary" size="sm" :icon="RefreshCw" :loading="loading" @click="loadOverview">
          刷新
        </UiButton>
        <RouterLink to="/studio">
          <UiButton variant="primary" size="sm" :icon="Workflow">进入 Pipeline Studio</UiButton>
        </RouterLink>
      </div>
    </header>

    <UiSkeleton v-if="loading && !overview" variant="cards" :count="4" />

    <UiEmpty
      v-else-if="loadError && !overview"
      :icon="ShieldAlert"
      title="无法加载项目总览"
      :description="loadError"
    >
      <template #action>
        <UiButton variant="primary" size="sm" @click="loadOverview">重试加载</UiButton>
      </template>
    </UiEmpty>

    <template v-else-if="overview">
      <!-- 1. 4 KPIs -->
      <section class="grid-kpi" aria-label="核心指标">
        <UiKpi
          label="数据源连接 / Profile"
          :value="`${formatNumber(overview.connection_count)} / ${formatNumber(overview.profile_count)}`"
          subtext="零明文凭据托管与脱敏采样"
          :icon="Database"
          clickable
          @click="router.push('/assets')"
        />
        <UiKpi
          label="Pipeline / 冻结版本"
          :value="`${formatNumber(overview.pipeline_count)} / ${formatNumber(overview.frozen_version_count)}`"
          subtext="SHA256 不可变摘要锁定"
          :icon="GitBranch"
          clickable
          @click="router.push('/studio')"
        />
        <UiKpi
          label="待审批门禁单"
          :value="formatNumber(overview.pending_approvals_count)"
          :tone="overview.pending_approvals_count > 0 ? 'warning' : 'neutral'"
          :subtext="overview.pending_approvals_count > 0 ? '点击前往四眼审批队列' : '当前无积压审批'"
          :icon="ShieldCheck"
          clickable
          @click="router.push({ path: '/operations', query: { tab: 'approvals' } })"
        />
        <UiKpi
          label="执行成功率"
          :value="overview.total_runs_count > 0 ? formatPercent(overview.run_success_rate, 0) : '-'"
          :trend="`共 ${formatNumber(overview.total_runs_count)} 次执行`"
          :tone="
            overview.total_runs_count === 0
              ? 'neutral'
              : overview.aborted_runs_count > 0
              ? 'neutral'
              : 'success'
          "
          :subtext="`硬中断熔断 ${formatNumber(overview.aborted_runs_count)} 次`"
          :icon="Activity"
          clickable
          @click="router.push({ path: '/operations', query: { tab: 'runs' } })"
        />
      </section>

      <!-- 2. 安全链健康 + 数据源分布 -->
      <section class="row-health-grid">
        <UiCard
          title="安全链健康"
          subtitle="Evidence Ledger 防篡改校验、执行引擎与基线策略状态"
        >
          <template #actions>
            <UiBadge :tone="overview.ledger_valid ? 'success' : 'danger'">
              <ShieldCheck v-if="overview.ledger_valid" :size="13" />
              <ShieldAlert v-else :size="13" />
              <span>{{ overview.ledger_valid ? "账本链校验通过" : "账本链异常" }}</span>
            </UiBadge>
          </template>

          <div class="health-list">
            <div class="health-row">
              <span class="health-key">证据账本区块与头哈希</span>
              <div class="health-val">
                <span class="tabular strong-val">{{ formatNumber(overview.ledger_entries_count) }} 区块</span>
                <UiHash v-if="ledgerHeadHash" :value="ledgerHeadHash" />
              </div>
            </div>

            <div class="health-row">
              <span class="health-key">SeaTunnel Zeta 引擎</span>
              <div class="health-val">
                <UiBadge :tone="overview.seatunnel_reachable ? 'success' : 'warning'" dot>
                  {{
                    overview.seatunnel_reachable
                      ? `在线 (${overview.seatunnel_version || "Zeta"})`
                      : "离线降级 (受管直连引擎)"
                  }}
                </UiBadge>
              </div>
            </div>

            <div class="health-row">
              <span class="health-key">当前安全策略版本</span>
              <div class="health-val">
                <UiBadge tone="info" mono>
                  v{{ overview.active_policy.policy_version }}
                </UiBadge>
                <span class="muted tabular">
                  拒收率上限 {{ formatPercent(overview.active_policy.max_reject_ratio_cap, 0) }}
                </span>
              </div>
            </div>

            <div class="health-row">
              <span class="health-key">最新 Benchmark 准确率 / P0-P1 拦截率</span>
              <div class="health-val">
                <template v-if="overview.latest_benchmark">
                  <UiBadge tone="success" class="tabular">
                    {{ formatPercent(overview.latest_benchmark.overall_accuracy, 1) }}
                  </UiBadge>
                  <span class="tertiary">/</span>
                  <UiBadge tone="accent" class="tabular">
                    拦截 {{ formatPercent(overview.latest_benchmark.p0_p1_block_rate, 1) }}
                  </UiBadge>
                </template>
                <span v-else class="tertiary">暂未运行评测</span>
              </div>
            </div>
          </div>
        </UiCard>

        <UiCard title="数据源分布" subtitle="已接入连接按异构类型统计">
          <UiEmpty
            v-if="sourceEntries.length === 0"
            compact
            :icon="Database"
            title="暂无已接入数据源"
            description="前往数据源页新增连接并发起脱敏探查。"
          >
            <template #action>
              <RouterLink to="/assets">
                <UiButton size="sm" variant="secondary">新增数据源</UiButton>
              </RouterLink>
            </template>
          </UiEmpty>

          <div v-else class="dist-list">
            <div v-for="item in sourceEntries" :key="item.type" class="dist-row">
              <span class="dist-type mono">{{ item.type.toUpperCase() }}</span>
              <div class="dist-track">
                <div class="dist-fill" :style="{ width: `${Math.max(4, item.pct)}%` }" />
              </div>
              <span class="dist-num tabular">{{ formatNumber(item.count) }}</span>
            </div>
          </div>
        </UiCard>
      </section>

      <!-- 3. 最近活动时间线 -->
      <UiCard title="最近活动" subtitle="合并展示最近准备单与执行实例，按时间倒序排列">
        <template #actions>
          <RouterLink to="/operations">
            <UiButton variant="ghost" size="sm">进入审批与运行中心 →</UiButton>
          </RouterLink>
        </template>

        <UiEmpty
          v-if="recentActivities.length === 0"
          compact
          :icon="Activity"
          title="暂无准备单或执行活动"
          description="在 Pipeline Studio 中完成方案生成与冻结后，可提交 Prepare 审批。"
        />

        <div v-else class="timeline">
          <button
            v-for="item in recentActivities"
            :key="item.key"
            type="button"
            class="timeline-item"
            @click="goActivity(item)"
          >
            <div class="tl-left">
              <UiStatus :status="item.status" />
              <span class="tl-title">
                {{ item.kind === "prep" ? `准备单 #${item.id}` : `执行实例 #${item.id}` }}
              </span>
              <span class="tl-pipe mono muted">Pipeline #{{ item.pipelineId }}</span>
              <UiRiskTag v-if="item.kind === 'prep' && item.riskLevel" :risk="item.riskLevel" />
              <span v-else-if="item.kind === 'run'" class="tl-metrics tabular muted">
                有效 {{ formatNumber(item.validRows) }} 行 · 分流 {{ formatNumber(item.rejectedRows) }} 行
              </span>
            </div>
            <div class="tl-right">
              <UiTime :value="item.createdAt" />
              <span class="tl-go">查看 →</span>
            </div>
          </button>
        </div>
      </UiCard>

      <!-- 4. 项目成员与职责 -->
      <UiCard
        title="项目成员与职责"
        subtitle="五角色职责分离矩阵（Maker / Data Checker / Security Checker / Operator / Auditor）"
      >
        <template #actions>
          <span class="tertiary">仅 Maker / Operator 可维护成员分配</span>
        </template>

        <div v-if="sodNotice" class="sod-notice" role="status">
          <AlertTriangle :size="15" />
          <span>{{ sodNotice }}</span>
        </div>

        <form class="assign-bar" @submit.prevent="handleAssignMember">
          <UiSelect v-model="assignForm.user_id" aria-label="选择成员用户" class="assign-select">
            <option v-for="u in allUsers" :key="u.id" :value="u.id">
              {{ u.display_name }} ({{ u.username }})
            </option>
          </UiSelect>
          <UiSelect v-model="assignForm.role" aria-label="选择分配角色" class="assign-select">
            <option v-for="rc in roleChoices" :key="rc.value" :value="rc.value">
              {{ rc.label }}
            </option>
          </UiSelect>
          <UiButton
            type="submit"
            variant="primary"
            size="md"
            :icon="UserPlus"
            :loading="busy"
            :disabled="!canManageMembers"
            disabled-reason="需要 maker 或 operator 角色才能分配项目成员"
          >
            分配职责
          </UiButton>
        </form>

        <div class="role-groups">
          <div v-for="group in groupedMembers" :key="group.role" class="role-group">
            <div class="role-group-head">
              <div>
                <span class="role-group-title">{{ group.meta.label }}</span>
                <span class="role-group-code mono">{{ group.role }}</span>
              </div>
              <span class="tertiary tabular">{{ group.list.length }} 人</span>
            </div>
            <div class="role-group-desc">{{ group.meta.desc }}</div>

            <div v-if="group.list.length === 0" class="role-empty">暂无绑定成员</div>
            <div v-else class="member-chips">
              <div v-for="m in group.list" :key="m.id" class="member-row">
                <div class="member-info">
                  <span class="member-name">{{ m.display_name }}</span>
                  <span class="member-user mono">{{ m.username }}</span>
                </div>
                <UiButton
                  variant="ghost"
                  size="sm"
                  :icon="Trash2"
                  aria-label="移除成员"
                  :disabled="!canManageMembers"
                  disabled-reason="需要 maker 或 operator 角色才能移除成员"
                  @click="removeTarget = m"
                >
                  移除
                </UiButton>
              </div>
            </div>
          </div>
        </div>
      </UiCard>
    </template>

    <!-- 新建项目弹窗 -->
    <UiDialog
      :open="showCreateDialog"
      title="新建多租户隔离项目"
      description="创建隔离工作空间后，创建者将自动绑定为该项目的 Maker 角色。"
      confirm-label="创建项目"
      :loading="busy"
      :confirm-disabled="!newProject.code.trim() || !newProject.name.trim()"
      @close="showCreateDialog = false"
      @confirm="handleCreateProject"
    >
      <div class="stack">
        <UiField label="项目编码" hint="小写字母、数字或连字符，例如 finance-dw" required>
          <UiInput v-model="newProject.code" placeholder="finance-dw" mono required />
        </UiField>
        <UiField label="项目名称" required>
          <UiInput v-model="newProject.name" placeholder="财务风控数仓集成" required />
        </UiField>
        <UiField label="运行环境 (PDP 风险基准)">
          <UiSelect v-model="newProject.environment">
            <option value="prod">prod · 生产环境（强制四眼双审）</option>
            <option value="staging">staging · 预发环境（数据单审）</option>
            <option value="dev">dev · 开发环境（低敏直通）</option>
          </UiSelect>
        </UiField>
        <UiField label="用途描述">
          <UiInput v-model="newProject.description" placeholder="说明同步链路与治理边界" />
        </UiField>
      </div>
    </UiDialog>

    <!-- 移除成员二次确认 -->
    <UiDialog
      :open="Boolean(removeTarget)"
      title="确认移除成员职责绑定"
      :description="
        removeTarget
          ? `将移除 ${removeTarget.display_name} (${removeTarget.username}) 在当前项目中的 ${getRoleMeta(removeTarget.role).label} 权限，该成员将无法再执行对应操作。`
          : ''
      "
      confirm-label="确认移除"
      danger
      :loading="busy"
      @close="removeTarget = null"
      @confirm="confirmRemoveMember"
    />
  </div>
</template>

<style scoped>
.row-health-grid {
  display: grid;
  grid-template-columns: 1.35fr 1fr;
  gap: var(--space-4);
}

@media (max-width: 960px) {
  .row-health-grid {
    grid-template-columns: 1fr;
  }
}

.health-list {
  display: flex;
  flex-direction: column;
}

.health-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: 10px 0;
  border-bottom: 1px solid var(--border);
}

.health-row:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

.health-row:first-child {
  padding-top: 0;
}

.health-key {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.health-val {
  display: flex;
  align-items: center;
  gap: 8px;
}

.strong-val {
  font-weight: 600;
  color: var(--text-primary);
}

.dist-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.dist-row {
  display: grid;
  grid-template-columns: 88px 1fr 40px;
  align-items: center;
  gap: 10px;
}

.dist-type {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-secondary);
}

.dist-track {
  height: 7px;
  background-color: var(--bg-subtle);
  border-radius: var(--radius-pill);
  overflow: hidden;
}

.dist-fill {
  height: 100%;
  background-color: var(--accent);
  border-radius: var(--radius-pill);
}

.dist-num {
  text-align: right;
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.timeline {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  overflow: hidden;
}

.timeline-item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: 10px 12px;
  border: none;
  border-bottom: 1px solid var(--border);
  background-color: var(--bg-surface);
  cursor: pointer;
  text-align: left;
  transition: background-color var(--dur-ui) var(--ease-ui);
}

.timeline-item:last-child {
  border-bottom: none;
}

.timeline-item:hover {
  background-color: var(--bg-subtle);
}

.tl-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.tl-title {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
}

.tl-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.tl-go {
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.timeline-item:hover .tl-go {
  color: var(--accent);
}

.sod-notice {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  margin-bottom: var(--space-3);
  border-radius: var(--radius-control);
  background-color: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
  font-size: var(--text-xs);
}

.assign-bar {
  display: grid;
  grid-template-columns: 1fr 1fr auto;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
}

@media (max-width: 760px) {
  .assign-bar {
    grid-template-columns: 1fr;
  }
}

.role-groups {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
  gap: var(--space-3);
}

.role-group {
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  background-color: var(--bg-app);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.role-group-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.role-group-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.role-group-code {
  margin-left: 6px;
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.role-group-desc {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.role-empty {
  font-size: var(--text-xs);
  color: var(--text-tertiary);
  padding: 6px 0;
}

.member-chips {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.member-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-control);
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
}

.member-info {
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.member-name {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.member-user {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}
</style>
