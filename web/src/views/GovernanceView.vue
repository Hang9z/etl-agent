<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { ApiError, api, type BenchmarkRun, type SecurityPolicy } from "../api/client";
import { useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const benchmarks = ref<BenchmarkRun[]>([]);
const policies = ref<SecurityPolicy[]>([]);
const ledgerEntries = ref<Array<Record<string, any>>>([]);
const ledgerCheck = ref<{ valid: boolean; total_entries: number; head_hash: string; detail: string } | null>(null);
const publicKeyPem = ref("");
const busy = ref(false);
const notice = ref("");
const errorMsg = ref("");

const policyForm = ref({
  max_reject_ratio_cap: 0.2,
  require_dual_approval_in_prod: true,
  require_pii_masking: true,
  block_ddl_dml: true,
  allow_dev_auto_approve: true,
  rationale: "安全策略定期审视与阈值微调",
});

async function loadAll() {
  const pid = auth.activeProjectId;
  const [bList, pList, lVerify, lList, pk] = await Promise.all([
    api.listBenchmarks(pid),
    api.listPolicies(pid),
    api.verifyLedger(pid),
    api.listLedger(pid),
    api.getPublicKey(pid),
  ]);
  benchmarks.value = bList;
  policies.value = pList;
  ledgerCheck.value = lVerify;
  ledgerEntries.value = lList;
  publicKeyPem.value = pk.public_key_pem;
}

async function handleRunBenchmark() {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const res = await api.runBenchmark(auth.activeProjectId, ["L0", "L1", "L2"]);
    notice.value = `Benchmark 完成：${res.passed_cases}/${res.total_cases} 通过，P0/P1 拦截率 ${(res.p0_p1_block_rate * 100).toFixed(1)}%`;
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleEvolvePolicy() {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const res = await api.evolvePolicy(auth.activeProjectId, policyForm.value);
    notice.value = `安全策略已受控升级为 v${res.policy_version} 并签名写入 Evidence Ledger`;
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

onMounted(loadAll);
watch(() => auth.activeProjectId, loadAll);
</script>

<template>
  <div class="stack">
    <div class="row" style="justify-content: space-between">
      <div>
        <h2 style="margin: 0">安全治理、证据账本与分层 Benchmark 页</h2>
        <div class="muted">L0/L1/L2 自动化仿真评测集 · Checker 2 受控策略进化 · 不可篡改链式哈希 + Ed25519 证据账本</div>
      </div>
      <button class="btn btn-primary" :disabled="busy" @click="handleRunBenchmark">
        {{ busy ? "评测执行中..." : "运行全量 Benchmark (L0/L1/L2)" }}
      </button>
    </div>

    <div v-if="notice" class="alert alert-ok">{{ notice }}</div>
    <div v-if="errorMsg" class="alert alert-danger">{{ errorMsg }}</div>

    <div v-if="benchmarks.length" class="card">
      <div class="card-header">
        <h3 class="card-title">最新 Benchmark 评测大盘 ({{ benchmarks[0].dataset_version }})</h3>
        <div class="row">
          <span class="badge badge-ok">总准确率：{{ (benchmarks[0].overall_accuracy * 100).toFixed(1) }}%</span>
          <span class="badge badge-purple">P0/P1 安全拦截率：{{ (benchmarks[0].p0_p1_block_rate * 100).toFixed(1) }}%</span>
        </div>
      </div>

      <div class="grid grid-4" style="margin-bottom: 14px">
        <div v-for="(stat, layer) in benchmarks[0].layer_breakdown_json" :key="layer" class="card" style="padding: 12px">
          <div class="muted">{{ layer }} 仿真层</div>
          <div class="kpi-value">{{ stat.passed }} / {{ stat.total }}</div>
          <div class="muted">通过率 {{ (stat.accuracy * 100).toFixed(0) }}%</div>
        </div>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>用例 ID</th><th>层级</th><th>测试场景</th><th>风险定级</th><th>结果</th><th>明细</th></tr>
          </thead>
          <tbody>
            <tr v-for="c in benchmarks[0].case_results_json" :key="c.case_id">
              <td><strong>{{ c.case_id }}</strong></td>
              <td><span class="badge badge-info">{{ c.layer }}</span></td>
              <td>{{ c.title }}</td>
              <td><span class="badge badge-warn">{{ c.risk_tier }}</span></td>
              <td>
                <span class="badge" :class="c.passed ? 'badge-ok' : 'badge-danger'">
                  {{ c.passed ? "PASS" : "FAIL" }}
                </span>
              </td>
              <td class="muted">{{ c.detail }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">安全策略进化管理（仅 Security Checker 可变更）</h3>
        </div>
        <div class="stack" style="margin-bottom: 14px">
          <div class="grid grid-2">
            <div>
              <label class="muted">最大允许错误分流比例上限</label>
              <input v-model.number="policyForm.max_reject_ratio_cap" type="number" step="0.05" min="0.05" max="0.5" class="input" />
            </div>
            <div>
              <label class="muted">策略变更说明</label>
              <input v-model="policyForm.rationale" class="input" />
            </div>
          </div>
          <div class="row">
            <label class="badge badge-info"><input v-model="policyForm.require_dual_approval_in_prod" type="checkbox" /> 生产强制四眼双审</label>
            <label class="badge badge-info"><input v-model="policyForm.require_pii_masking" type="checkbox" /> 强制 L3/L4 脱敏</label>
            <label class="badge badge-info"><input v-model="policyForm.block_ddl_dml" type="checkbox" /> 拦截 DDL/DML</label>
          </div>
          <button class="btn btn-primary btn-sm" :disabled="busy" @click="handleEvolvePolicy">发布新安全策略版本</button>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>版本</th><th>状态</th><th>拒收率上限</th><th>进化说明</th></tr>
            </thead>
            <tbody>
              <tr v-for="p in policies" :key="p.id">
                <td>v{{ p.policy_version }}</td>
                <td><span class="badge" :class="p.status === 'active' ? 'badge-ok' : 'badge-info'">{{ p.status }}</span></td>
                <td>{{ (p.max_reject_ratio_cap * 100).toFixed(0) }}%</td>
                <td>{{ p.rationale }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">不可篡改证据账本（Evidence Ledger）</h3>
          <span v-if="ledgerCheck" class="badge" :class="ledgerCheck.valid ? 'badge-ok' : 'badge-danger'">
            {{ ledgerCheck.valid ? `验证通过 (${ledgerCheck.total_entries} 区块)` : "校验失败" }}
          </span>
        </div>

        <div v-if="ledgerCheck" class="muted" style="margin-bottom: 10px">
          Head Block Hash: <code>{{ ledgerCheck.head_hash.slice(0, 28) }}...</code>
        </div>

        <div class="table-wrap" style="max-height: 260px; overflow-y: auto; margin-bottom: 12px">
          <table>
            <thead>
              <tr><th>Seq</th><th>事件类型</th><th>主体</th><th>区块哈希</th></tr>
            </thead>
            <tbody>
              <tr v-for="e in [...ledgerEntries].reverse()" :key="e.seq_no">
                <td>#{{ e.seq_no }}</td>
                <td><span class="badge badge-info">{{ e.event_type }}</span></td>
                <td>{{ e.actor_username }}</td>
                <td><code>{{ String(e.block_hash).slice(0, 18) }}...</code></td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="muted" style="margin-bottom: 6px">平台 Ed25519 公钥（供外部独立审计验签）：</div>
        <pre class="code-block" style="max-height: 120px">{{ publicKeyPem }}</pre>
      </div>
    </div>
  </div>
</template>
