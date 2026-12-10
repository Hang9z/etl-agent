<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import {
  ApiError,
  api,
  type ProjectMember,
  type ProjectOverview,
  type UserBrief,
} from "../api/client";
import { useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const overview = ref<ProjectOverview | null>(null);
const members = ref<ProjectMember[]>([]);
const allUsers = ref<UserBrief[]>([]);
const loading = ref(false);
const busy = ref(false);
const showCreateProject = ref(false);
const notice = ref("");
const sodWarning = ref("");
const errorMsg = ref("");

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

const roleChoices = [
  { value: "maker", label: "maker (数据工程师)" },
  { value: "data_checker", label: "data_checker (数据审批人)" },
  { value: "security_checker", label: "security_checker (安全审批人)" },
  { value: "operator", label: "operator (系统操作员)" },
  { value: "auditor", label: "auditor (审计人员)" },
];

async function loadOverview() {
  loading.value = true;
  errorMsg.value = "";
  const pid = auth.activeProjectId;
  try {
    const [ov, mems, users] = await Promise.all([
      api.getOverview(pid),
      api.listMembers(pid),
      api.listUsers(),
    ]);
    overview.value = ov;
    members.value = mems;
    allUsers.value = users;
    if (!assignForm.value.user_id && users.length > 0) {
      assignForm.value.user_id = users[0].id;
    }
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    loading.value = false;
  }
}

async function handleCreateProject() {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const created = await api.createProject(newProject.value);
    await auth.hydrate();
    auth.selectProject(created.id);
    newProject.value = { code: "", name: "", environment: "prod", description: "" };
    showCreateProject.value = false;
    notice.value = `已创建隔离项目「${created.name}」并切换为当前工作空间`;
    await loadOverview();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleAssignMember() {
  if (!assignForm.value.user_id) return;
  errorMsg.value = "";
  notice.value = "";
  sodWarning.value = "";
  busy.value = true;
  try {
    const added = await api.assignMember(
      auth.activeProjectId,
      assignForm.value.user_id,
      assignForm.value.role
    );
    notice.value = `已为 ${added.display_name} 分配角色 ${added.role}`;
    if (added.separation_notice) {
      sodWarning.value = added.separation_notice;
    }
    await auth.hydrate();
    await loadOverview();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleRemoveMember(memberId: number) {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    await api.removeMember(auth.activeProjectId, memberId);
    notice.value = `已移除项目成员绑定 #${memberId}`;
    await auth.hydrate();
    await loadOverview();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

onMounted(loadOverview);
watch(() => auth.activeProjectId, loadOverview);
</script>

<template>
  <div class="stack">
    <div class="row" style="justify-content: space-between">
      <div>
        <h2 style="margin: 0">总览工作台与多租户职责治理</h2>
        <div class="muted">受管数据源、Pipeline 冻结版本、五角色 SoD 配置与 Harness 证据链健康态势</div>
      </div>
      <div class="row">
        <button class="btn btn-sm" @click="showCreateProject = !showCreateProject">
          {{ showCreateProject ? "收起新建项目" : "+ 新建多租户项目" }}
        </button>
        <RouterLink to="/studio" class="btn btn-primary btn-sm">+ 进入 Pipeline Studio</RouterLink>
        <button class="btn btn-sm" :disabled="loading" @click="loadOverview">刷新大盘</button>
      </div>
    </div>

    <div v-if="notice" class="alert alert-ok">{{ notice }}</div>
    <div v-if="sodWarning" class="alert alert-warn">{{ sodWarning }}</div>
    <div v-if="errorMsg" class="alert alert-danger">{{ errorMsg }}</div>

    <div v-if="showCreateProject" class="card">
      <div class="card-header">
        <h3 class="card-title">创建新项目（多租户强隔离，创建者自动绑定 Maker）</h3>
      </div>
      <form class="grid grid-4" @submit.prevent="handleCreateProject">
        <div>
          <label class="muted">项目编码 (小写字母/数字/-)</label>
          <input v-model="newProject.code" class="input" placeholder="e.g. finance-dw" required />
        </div>
        <div>
          <label class="muted">项目名称</label>
          <input v-model="newProject.name" class="input" placeholder="如 财务风控数仓" required />
        </div>
        <div>
          <label class="muted">运行环境 (PDP 风险基准)</label>
          <select v-model="newProject.environment" class="select">
            <option value="prod">prod (强制双审)</option>
            <option value="staging">staging (数据单审)</option>
            <option value="dev">dev (低敏直通)</option>
          </select>
        </div>
        <div>
          <label class="muted">描述</label>
          <div class="row">
            <input v-model="newProject.description" class="input" placeholder="项目用途说明" />
            <button class="btn btn-primary btn-sm" type="submit" :disabled="busy">创建</button>
          </div>
        </div>
      </form>
    </div>

    <template v-if="overview">
      <div class="grid grid-4">
        <div class="card">
          <div class="muted">受管数据源连接 / Profile</div>
          <div class="kpi-value">{{ overview.connection_count }} / {{ overview.profile_count }}</div>
          <div class="muted">全链路零明文凭据托管</div>
        </div>
        <div class="card">
          <div class="muted">Pipeline / 冻结不可变版本</div>
          <div class="kpi-value">{{ overview.pipeline_count }} / {{ overview.frozen_version_count }}</div>
          <div class="muted">SHA256 签名摘要锁定</div>
        </div>
        <div class="card">
          <div class="muted">待审批门禁单 (Four-Eyes)</div>
          <div class="kpi-value" style="color: var(--amber)">{{ overview.pending_approvals_count }}</div>
          <div class="muted">强制申请人自批与双槽混用拦截</div>
        </div>
        <div class="card">
          <div class="muted">执行成功率 / 总执行次数</div>
          <div class="kpi-value" style="color: var(--emerald)">
            {{ (overview.run_success_rate * 100).toFixed(0) }}% ({{ overview.total_runs_count }})
          </div>
          <div class="muted">硬中断熔断数：{{ overview.aborted_runs_count }}</div>
        </div>
      </div>

      <div class="grid grid-2">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">基础引擎与安全底座状态</h3>
            <span class="badge" :class="overview.ledger_valid ? 'badge-ok' : 'badge-danger'">
              {{ overview.ledger_valid ? "Ledger 链校验通过" : "Ledger 链异常" }}
            </span>
          </div>
          <div class="stack" style="gap: 10px">
            <div class="row" style="justify-content: space-between">
              <span class="muted">SeaTunnel Zeta 引擎</span>
              <span class="badge" :class="overview.seatunnel_reachable ? 'badge-ok' : 'badge-warn'">
                {{ overview.seatunnel_reachable ? `在线 (${overview.seatunnel_version})` : "离线降级" }}
              </span>
            </div>
            <div class="row" style="justify-content: space-between">
              <span class="muted">证据账本总区块数</span>
              <strong>{{ overview.ledger_entries_count }}</strong>
            </div>
            <div class="row" style="justify-content: space-between">
              <span class="muted">当前安全策略版本</span>
              <span class="badge badge-info">
                v{{ overview.active_policy.policy_version }} · 最大拒收上限 {{ (overview.active_policy.max_reject_ratio_cap * 100).toFixed(0) }}%
              </span>
            </div>
            <div class="row" style="justify-content: space-between">
              <span class="muted">最新 Benchmark 准确率 / P0-P1 拦截率</span>
              <span v-if="overview.latest_benchmark" class="badge badge-ok">
                {{ (overview.latest_benchmark.overall_accuracy * 100).toFixed(1) }}% /
                {{ (overview.latest_benchmark.p0_p1_block_rate * 100).toFixed(1) }}%
              </span>
              <span v-else class="muted">暂未运行</span>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title">异构数据源分布</h3>
          </div>
          <div v-if="Object.keys(overview.source_type_distribution).length === 0" class="muted">暂无数据源</div>
          <div v-else class="stack" style="gap: 10px">
            <div
              v-for="(cnt, stype) in overview.source_type_distribution"
              :key="stype"
              class="row"
              style="justify-content: space-between"
            >
              <span class="badge badge-info">{{ stype.toUpperCase() }}</span>
              <div style="flex: 1; height: 8px; background: #091020; border-radius: 999px; overflow: hidden">
                <div
                  style="height: 100%; background: var(--primary)"
                  :style="{ width: `${Math.min(100, (cnt / Math.max(1, overview.connection_count)) * 100)}%` }"
                />
              </div>
              <strong>{{ cnt }}</strong>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">项目成员与五角色职责分离配置 (Maker / Checker1 / Checker2 / Operator / Auditor)</h3>
          <span class="muted">仅 Maker / Operator 可维护成员分配</span>
        </div>
        <div class="grid grid-2" style="margin-bottom: 14px">
          <div class="row">
            <select v-model.number="assignForm.user_id" class="select" style="flex: 1">
              <option v-for="u in allUsers" :key="u.id" :value="u.id">
                {{ u.display_name }} ({{ u.username }})
              </option>
            </select>
            <select v-model="assignForm.role" class="select" style="flex: 1">
              <option v-for="rc in roleChoices" :key="rc.value" :value="rc.value">{{ rc.label }}</option>
            </select>
            <button class="btn btn-primary btn-sm" :disabled="busy" @click="handleAssignMember">分配职责</button>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>成员</th><th>用户名</th><th>职责角色</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="m in members" :key="m.id">
                <td><strong>{{ m.display_name }}</strong></td>
                <td class="muted">{{ m.username }}</td>
                <td><span class="badge badge-purple">{{ m.role }}</span></td>
                <td>
                  <button class="btn btn-sm btn-danger" :disabled="busy" @click="handleRemoveMember(m.id)">移除</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="grid grid-2">
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">最近准备单 (Preparations)</h3>
            <RouterLink to="/operations" class="muted">前往审批 →</RouterLink>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr><th>ID</th><th>Pipeline</th><th>风险</th><th>状态</th></tr>
              </thead>
              <tbody>
                <tr v-for="p in overview.recent_preparations" :key="p.id">
                  <td>#{{ p.id }}</td>
                  <td>Pipeline #{{ p.pipeline_id }}</td>
                  <td><span class="badge badge-warn">{{ p.risk_level }}</span></td>
                  <td><span class="badge badge-info">{{ p.status }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title">最近执行实例 (ExecutionRuns)</h3>
            <RouterLink to="/operations" class="muted">查看报告 →</RouterLink>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr><th>Run ID</th><th>状态</th><th>有效行</th><th>分流错误行</th></tr>
              </thead>
              <tbody>
                <tr v-for="r in overview.recent_runs" :key="r.id">
                  <td>#{{ r.id }}</td>
                  <td>
                    <span
                      class="badge"
                      :class="r.status === 'succeeded' ? 'badge-ok' : r.status === 'aborted' ? 'badge-danger' : 'badge-info'"
                    >
                      {{ r.status }}
                    </span>
                  </td>
                  <td>{{ r.valid_rows }}</td>
                  <td>{{ r.rejected_rows }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
