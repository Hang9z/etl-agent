<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { ApiError, api, type ExecutionRun, type Preparation } from "../api/client";
import { useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const preparations = ref<Preparation[]>([]);
const runs = ref<ExecutionRun[]>([]);
const selectedPrep = ref<Preparation | null>(null);
const selectedRunReport = ref<Record<string, any> | null>(null);
const approvalComment = ref("审批核对无误，同意放行");
const notice = ref("");
const errorMsg = ref("");
const busy = ref(false);

async function loadAll() {
  const pid = auth.activeProjectId;
  const [preps, rList] = await Promise.all([api.listPreparations(pid), api.listRuns(pid)]);
  preparations.value = preps;
  runs.value = rList;
  if (!selectedPrep.value && preps.length > 0) selectedPrep.value = preps[0];
  if (selectedPrep.value) {
    selectedPrep.value = preps.find((p) => p.id === selectedPrep.value!.id) || preps[0] || null;
  }
  if (rList.length > 0 && !selectedRunReport.value) {
    await viewRunReport(rList[0].id);
  }
}

async function handleApprove(prepId: number, slotRole: string, decision: string) {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    selectedPrep.value = await api.approvePreparation(
      auth.activeProjectId,
      prepId,
      slotRole,
      decision,
      approvalComment.value
    );
    notice.value = `槽位 ${slotRole} 已完成决策：${decision}`;
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleCommit(prepId: number) {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const res = await api.commitPreparation(auth.activeProjectId, prepId);
    notice.value = `Commit 成功！已签发单次 Capability (${res.capability_jti}) 并创建 ExecutionRun #${res.execution_run.id}`;
    await loadAll();
    await viewRunReport(res.execution_run.id);
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleExecuteRun(runId: number) {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const res = await api.executeRun(auth.activeProjectId, runId);
    notice.value = `Run #${res.id} 执行结束，当前状态：${res.status}`;
    await loadAll();
    await viewRunReport(runId);
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleRollback(runId: number) {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const res = await api.rollbackRun(auth.activeProjectId, runId, "操作员控制台触发受管回滚");
    selectedRunReport.value = res;
    notice.value = `Run #${runId} 已执行受管回滚：${res.rollback_summary?.action}`;
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function viewRunReport(runId: number) {
  selectedRunReport.value = await api.getRunReport(auth.activeProjectId, runId);
}

onMounted(loadAll);
watch(() => auth.activeProjectId, loadAll);
</script>

<template>
  <div class="stack">
    <div class="row" style="justify-content: space-between">
      <div>
        <h2 style="margin: 0">运行中心与四眼审批控制台</h2>
        <div class="muted">Prepare 准备单冻结事实 · 四眼职责分离审批 · Commit 签发 Capability · 质量分流与受管回滚</div>
      </div>
      <button class="btn btn-sm" @click="loadAll">刷新状态</button>
    </div>

    <div v-if="notice" class="alert alert-ok">{{ notice }}</div>
    <div v-if="errorMsg" class="alert alert-danger">{{ errorMsg }}</div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">1. Prepare 准备单与四眼审批面板</h3>
        </div>
        <div class="table-wrap" style="margin-bottom: 14px">
          <table>
            <thead>
              <tr><th>ID</th><th>风险 / 决策</th><th>环境</th><th>状态</th></tr>
            </thead>
            <tbody>
              <tr
                v-for="p in preparations"
                :key="p.id"
                style="cursor: pointer"
                @click="selectedPrep = p"
              >
                <td><strong>#{{ p.id }}</strong></td>
                <td>
                  <span class="badge badge-warn">{{ p.risk_level }}</span>
                  <div class="muted">{{ p.policy_decision }}</div>
                </td>
                <td>{{ p.environment }}</td>
                <td><span class="badge badge-info">{{ p.status }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="selectedPrep" class="stack">
          <div class="card" style="background: #0b1324">
            <div class="row" style="justify-content: space-between">
              <strong>Preparation #{{ selectedPrep.id }} 冻结事实</strong>
              <span class="badge badge-purple">{{ selectedPrep.max_sensitivity_level }}</span>
            </div>
            <div class="muted" style="margin-top: 6px">
              Artifact SHA256: <code>{{ selectedPrep.artifact_sha256.slice(0, 24) }}...</code><br />
              Input Fingerprint: <code>{{ selectedPrep.input_fingerprint_sha256.slice(0, 24) }}...</code>
            </div>
            <div style="margin-top: 8px; font-size: 12px">
              <strong>回滚方案：</strong> {{ JSON.stringify(selectedPrep.rollback_plan) }}
            </div>
          </div>

          <div>
            <label class="muted">审批备注</label>
            <input v-model="approvalComment" class="input" />
          </div>

          <div
            v-for="slot in selectedPrep.approval_slots"
            :key="slot.id"
            class="card"
            style="padding: 12px"
          >
            <div class="row" style="justify-content: space-between">
              <div>
                <strong>职责槽位：{{ slot.slot_role }}</strong>
                <div class="muted">当前状态：{{ slot.decision }} {{ slot.comment ? `(${slot.comment})` : "" }}</div>
              </div>
              <div v-if="slot.decision === 'pending' && selectedPrep.status === 'pending_approval'" class="row">
                <button
                  class="btn btn-sm btn-emerald"
                  :disabled="busy"
                  @click="handleApprove(selectedPrep.id, slot.slot_role, 'approved')"
                >
                  通过
                </button>
                <button
                  class="btn btn-sm btn-danger"
                  :disabled="busy"
                  @click="handleApprove(selectedPrep.id, slot.slot_role, 'rejected')"
                >
                  驳回
                </button>
              </div>
              <span v-else class="badge" :class="slot.decision === 'approved' ? 'badge-ok' : 'badge-danger'">
                {{ slot.decision }}
              </span>
            </div>
          </div>

          <button
            class="btn btn-primary"
            :disabled="busy || selectedPrep.status !== 'approved'"
            @click="handleCommit(selectedPrep.id)"
          >
            Operator Commit（签发单次 Ed25519 Capability + 写 Outbox）
          </button>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">2. 执行监控、质量分流与可解释诊断区</h3>
        </div>
        <div class="table-wrap" style="margin-bottom: 14px">
          <table>
            <thead>
              <tr><th>Run</th><th>状态</th><th>Capability JTI</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="r in runs" :key="r.id">
                <td><strong>#{{ r.id }}</strong></td>
                <td>
                  <span
                    class="badge"
                    :class="
                      r.status === 'succeeded'
                        ? 'badge-ok'
                        : r.status === 'aborted'
                        ? 'badge-danger'
                        : 'badge-info'
                    "
                  >
                    {{ r.status }}
                  </span>
                </td>
                <td><code>{{ r.capability_jti.slice(0, 14) }}...</code></td>
                <td>
                  <div class="row">
                    <button
                      v-if="r.status === 'queued'"
                      class="btn btn-sm btn-primary"
                      :disabled="busy"
                      @click="handleExecuteRun(r.id)"
                    >
                      执行数据面
                    </button>
                    <button
                      v-if="['aborted', 'failed', 'succeeded'].includes(r.status)"
                      class="btn btn-sm btn-danger"
                      :disabled="busy"
                      @click="handleRollback(r.id)"
                    >
                      受管回滚
                    </button>
                    <button class="btn btn-sm" @click="viewRunReport(r.id)">诊断详情</button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="selectedRunReport" class="stack">
          <div class="grid grid-2">
            <div class="card" style="padding: 12px">
              <div class="muted">吞吐与原子发布度量</div>
              <div style="margin-top: 6px; font-size: 13px">
                读取行数：<strong>{{ selectedRunReport.metrics?.read_rows ?? "-" }}</strong><br />
                写入字节：<strong>{{ selectedRunReport.metrics?.written_bytes ?? "-" }}</strong><br />
                原子 Swap：<strong>{{ selectedRunReport.metrics?.atomic_swap_completed ? "已完成正式表切换" : "未切换（保护正式表）" }}</strong>
              </div>
            </div>
            <div class="card" style="padding: 12px">
              <div class="muted">QualityContract 分流统计</div>
              <div style="margin-top: 6px; font-size: 13px">
                有效写入：<strong>{{ selectedRunReport.quality_report?.valid_rows ?? 0 }}</strong><br />
                错误分流：<strong>{{ selectedRunReport.quality_report?.rejected_rows ?? 0 }}</strong>
                ({{ ((selectedRunReport.quality_report?.reject_ratio || 0) * 100).toFixed(1) }}%)<br />
                错误表：<code>{{ selectedRunReport.quality_report?.error_table || "-" }}</code>
              </div>
            </div>
          </div>

          <div v-if="selectedRunReport.diagnosis" class="alert alert-danger">
            <strong>可解释根因诊断 ({{ selectedRunReport.diagnosis.root_cause_category }})</strong>
            <div style="margin-top: 6px">{{ selectedRunReport.diagnosis.summary }}</div>
            <ul style="margin: 8px 0 0 18px; padding: 0">
              <li v-for="step in selectedRunReport.diagnosis.remediation_steps" :key="step">{{ step }}</li>
            </ul>
          </div>

          <div v-if="selectedRunReport.rollback_summary" class="alert alert-ok">
            <strong>受管回滚结果：</strong> {{ selectedRunReport.rollback_summary.action }} —
            {{ selectedRunReport.rollback_summary.reason }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
