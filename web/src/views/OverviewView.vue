<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { api, type ProjectOverview } from "../api/client";
import { useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const overview = ref<ProjectOverview | null>(null);
const loading = ref(false);
const errorMsg = ref("");

async function loadOverview() {
  loading.value = true;
  errorMsg.value = "";
  try {
    overview.value = await api.getOverview(auth.activeProjectId);
  } catch (err) {
    errorMsg.value = String(err);
  } finally {
    loading.value = false;
  }
}

onMounted(loadOverview);
watch(() => auth.activeProjectId, loadOverview);
</script>

<template>
  <div class="stack">
    <div class="row" style="justify-content: space-between">
      <div>
        <h2 style="margin: 0">总览工作台</h2>
        <div class="muted">受管数据源、Pipeline 冻结版本、四眼审批概况与 Harness 证据链健康态势</div>
      </div>
      <div class="row">
        <RouterLink to="/studio" class="btn btn-primary btn-sm">+ 进入 Pipeline Studio</RouterLink>
        <button class="btn btn-sm" :disabled="loading" @click="loadOverview">刷新大盘</button>
      </div>
    </div>

    <div v-if="errorMsg" class="alert alert-danger">{{ errorMsg }}</div>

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
