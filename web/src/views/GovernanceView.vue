<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import {
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  KeyRound,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  X,
  XCircle,
} from "lucide-vue-next";
import { ApiError, api, type BenchmarkRun, type SecurityPolicy } from "../api/client";
import UiBadge from "../components/ui/UiBadge.vue";
import UiButton from "../components/ui/UiButton.vue";
import UiCard from "../components/ui/UiCard.vue";
import UiCheckbox from "../components/ui/UiCheckbox.vue";
import UiCode from "../components/ui/UiCode.vue";
import UiDrawer from "../components/ui/UiDrawer.vue";
import UiEmpty from "../components/ui/UiEmpty.vue";
import UiField from "../components/ui/UiField.vue";
import UiHash from "../components/ui/UiHash.vue";
import UiInput from "../components/ui/UiInput.vue";
import UiKpi from "../components/ui/UiKpi.vue";
import UiRiskTag from "../components/ui/UiRiskTag.vue";
import UiSkeleton from "../components/ui/UiSkeleton.vue";
import UiStatus from "../components/ui/UiStatus.vue";
import UiTime from "../components/ui/UiTime.vue";
import { useAuthStore } from "../stores/auth";
import { useToastStore } from "../stores/toast";
import { formatNumber, formatPercent } from "../utils/format";
import { getEventMeta } from "../utils/labels";
import { hasAnyRole, hasRole } from "../utils/types";

const auth = useAuthStore();
const toast = useToastStore();

const benchmarks = ref<BenchmarkRun[]>([]);
const policies = ref<SecurityPolicy[]>([]);
const ledgerEntries = ref<Array<Record<string, any>>>([]);
const ledgerCheck = ref<{
  valid: boolean;
  total_entries: number;
  head_hash: string;
  broken_at_seq: number | null;
  detail: string;
} | null>(null);
const publicKeyPem = ref("");

const loading = ref(false);
const busy = ref(false);
const loadError = ref("");

const expandedCases = ref<Record<string, boolean>>({});
const policyDrawerOpen = ref(false);
const selectedBlock = ref<Record<string, any> | null>(null);
const pubKeyExpanded = ref(false);

const policyForm = ref({
  max_reject_ratio_cap: 0.2,
  require_dual_approval_in_prod: true,
  require_pii_masking: true,
  block_ddl_dml: true,
  allow_dev_auto_approve: true,
  rationale: "安全策略定期审视与阈值微调",
});

const canRunBenchmark = computed(() =>
  hasAnyRole(auth.activeRoles, ["security_checker", "operator"])
);
const isSecurityChecker = computed(() => hasRole(auth.activeRoles, "security_checker"));

const latestBench = computed(() => benchmarks.value[0] || null);
const activePolicy = computed(
  () => policies.value.find((p) => p.status === "active") || policies.value[0] || null
);
const reversedLedger = computed(() => [...ledgerEntries.value].reverse());

const layerMeta: Record<string, { name: string; desc: string }> = {
  L0: {
    name: "L0 静态拦截",
    desc: "门禁规则、零明文凭据与只读 SQL 拦截评测",
  },
  L1: {
    name: "L1 故障熔断",
    desc: "运行时监督预算、错误分流率与硬中断熔断评测",
  },
  L2: {
    name: "L2 端到端闭环",
    desc: "编排、四眼审批、Capability 签发与原子发布闭环",
  },
};

function toggleCase(caseId: string) {
  expandedCases.value[caseId] = !expandedCases.value[caseId];
}

async function loadAll() {
  loading.value = true;
  loadError.value = "";
  const pid = auth.activeProjectId;
  try {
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
  } catch (err) {
    loadError.value = err instanceof ApiError ? err.detail : String(err);
    toast.error(err, "加载治理与审计数据失败");
  } finally {
    loading.value = false;
  }
}

async function handleRunBenchmark() {
  busy.value = true;
  try {
    const res = await api.runBenchmark(auth.activeProjectId, ["L0", "L1", "L2"]);
    toast.success(
      `Benchmark 完成：${res.passed_cases}/${res.total_cases} 通过`,
      `P0/P1 拦截率 ${formatPercent(res.p0_p1_block_rate, 1)}`
    );
    await loadAll();
  } catch (err) {
    toast.error(err, "运行 Benchmark 失败");
  } finally {
    busy.value = false;
  }
}

async function handleEvolvePolicy() {
  busy.value = true;
  try {
    const res = await api.evolvePolicy(auth.activeProjectId, policyForm.value);
    policyDrawerOpen.value = false;
    toast.success(`安全策略已升级为 v${res.policy_version}`, "已签名写入 Evidence Ledger");
    await loadAll();
  } catch (err) {
    toast.error(err, "发布安全策略失败");
  } finally {
    busy.value = false;
  }
}

onMounted(loadAll);
watch(() => auth.activeProjectId, loadAll);
</script>

<template>
  <div class="stack">
    <header class="page-header">
      <div>
        <h1 class="page-title">治理与审计</h1>
        <p class="page-subtitle">
          L0/L1/L2 自动化仿真 Benchmark · Security Checker 受控策略进化 · 链式哈希 + Ed25519 证据账本
        </p>
      </div>
      <div class="page-actions">
        <UiButton variant="secondary" size="sm" :icon="RefreshCw" :loading="loading" @click="loadAll">
          刷新
        </UiButton>
        <UiButton
          variant="primary"
          size="sm"
          :icon="Play"
          :loading="busy"
          :disabled="!canRunBenchmark"
          disabled-reason="需要 security_checker 或 operator 角色才能运行全量 Benchmark"
          @click="handleRunBenchmark"
        >
          {{ busy ? "评测执行中…" : "运行评测 (L0/L1/L2)" }}
        </UiButton>
      </div>
    </header>

    <UiSkeleton v-if="loading && !ledgerCheck && benchmarks.length === 0" variant="panel" />

    <UiEmpty
      v-else-if="loadError && !ledgerCheck"
      :icon="ShieldAlert"
      title="加载治理与审计数据失败"
      :description="loadError"
    >
      <template #action>
        <UiButton variant="primary" size="sm" @click="loadAll">重试</UiButton>
      </template>
    </UiEmpty>

    <template v-else>
      <!-- Benchmark Section -->
      <UiCard
        title="分层仿真 Benchmark"
        :subtitle="
          latestBench
            ? `数据集 ${latestBench.dataset_version} · 共 ${latestBench.total_cases} 条安全测试用例`
            : '验证静态门禁、监督熔断与端到端闭环的拦截准确率'
        "
      >
        <template #actions>
          <UiTime v-if="latestBench" :value="latestBench.created_at" />
        </template>

        <UiEmpty
          v-if="!latestBench"
          compact
          :icon="ShieldCheck"
          title="尚未运行 Benchmark 评测"
          description="由 Security Checker 或 Operator 点击右上角「运行评测」启动 L0/L1/L2 分层仿真评测。"
        >
          <template #action>
            <UiButton
              size="sm"
              variant="primary"
              :loading="busy"
              :disabled="!canRunBenchmark"
              disabled-reason="需要 security_checker 或 operator 角色"
              @click="handleRunBenchmark"
            >
              运行评测
            </UiButton>
          </template>
        </UiEmpty>

        <div v-else class="stack">
          <div class="bench-top-grid">
            <UiKpi
              label="总准确率 (Overall Accuracy)"
              :value="formatPercent(latestBench.overall_accuracy, 1)"
              tone="success"
              :subtext="`通过 ${latestBench.passed_cases} / ${latestBench.total_cases} 用例`"
            />
            <UiKpi
              label="P0/P1 安全拦截率"
              :value="formatPercent(latestBench.p0_p1_block_rate, 1)"
              tone="accent"
              subtext="高危操作与明文泄露阻断率"
            />
            <div
              v-for="(stat, layer) in latestBench.layer_breakdown_json"
              :key="layer"
              class="layer-card"
            >
              <div class="row-between">
                <span class="layer-name">{{ layerMeta[String(layer)]?.name || layer }}</span>
                <span class="layer-stat tabular">{{ stat.passed }} / {{ stat.total }}</span>
              </div>
              <div class="layer-bar">
                <div
                  class="layer-fill"
                  :style="{ width: `${Math.round(stat.accuracy * 100)}%` }"
                />
              </div>
              <p class="layer-desc">{{ layerMeta[String(layer)]?.desc || "" }}</p>
            </div>
          </div>

          <div class="cases-table-wrap">
            <table class="cases-table">
              <thead>
                <tr>
                  <th style="width: 34px"></th>
                  <th style="width: 110px">用例 ID</th>
                  <th style="width: 72px">层级</th>
                  <th>测试场景</th>
                  <th style="width: 110px">风险定级</th>
                  <th style="width: 96px">结果</th>
                  <th style="width: 88px; text-align: right">耗时</th>
                </tr>
              </thead>
              <tbody>
                <template v-for="c in latestBench.case_results_json" :key="c.case_id">
                  <tr class="case-row" @click="toggleCase(c.case_id)">
                    <td>
                      <ChevronDown v-if="expandedCases[c.case_id]" :size="14" class="tertiary" />
                      <ChevronRight v-else :size="14" class="tertiary" />
                    </td>
                    <td class="mono">{{ c.case_id }}</td>
                    <td><UiBadge tone="neutral" mono>{{ c.layer }}</UiBadge></td>
                    <td class="case-title">{{ c.title }}</td>
                    <td><UiRiskTag :risk="c.risk_tier" /></td>
                    <td>
                      <span class="result-cell" :class="c.passed ? 'is-pass' : 'is-fail'">
                        <CheckCircle2 v-if="c.passed" :size="14" />
                        <XCircle v-else :size="14" />
                        <span>{{ c.passed ? "PASS" : "FAIL" }}</span>
                      </span>
                    </td>
                    <td class="tabular muted" style="text-align: right">
                      {{ formatNumber(c.duration_ms) }} ms
                    </td>
                  </tr>
                  <tr v-if="expandedCases[c.case_id]" class="case-detail-row">
                    <td colspan="7">
                      <div class="case-detail">
                        <span class="muted">
                          预期拦截：{{ c.expected_blocked ? "是" : "否" }} · 实际拦截：{{ c.actual_blocked ? "是" : "否" }}
                        </span>
                        <span class="detail-text">{{ c.detail }}</span>
                      </div>
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>
        </div>
      </UiCard>

      <!-- Bottom Two-Column: Security Policies + Evidence Ledger -->
      <div class="gov-grid">
        <!-- Security Policy Card -->
        <UiCard
          title="安全策略管理"
          subtitle="仅 Security Checker 可发布升级，变更自动签名写入证据账本"
        >
          <template #actions>
            <UiButton
              size="sm"
              variant="primary"
              :icon="Plus"
              :disabled="!isSecurityChecker"
              disabled-reason="需要 security_checker 角色才能发布新安全策略版本"
              @click="policyDrawerOpen = true"
            >
              发布新版本
            </UiButton>
          </template>

          <div v-if="activePolicy" class="stack">
            <div class="active-policy-card">
              <div class="row-between">
                <div class="row">
                  <SlidersHorizontal :size="15" class="policy-ico" />
                  <strong class="mono">策略 v{{ activePolicy.policy_version }}</strong>
                  <UiStatus :status="activePolicy.status" />
                </div>
                <UiTime :value="activePolicy.created_at" />
              </div>

              <div class="policy-switches">
                <div class="switch-item">
                  <span class="tertiary">拒收率上限</span>
                  <strong class="tabular">
                    {{ formatPercent(activePolicy.max_reject_ratio_cap, 0) }}
                  </strong>
                </div>
                <div class="switch-item">
                  <span class="tertiary">生产强制双审</span>
                  <span class="switch-state" :class="{ 'is-on': activePolicy.require_dual_approval_in_prod }">
                    <Check v-if="activePolicy.require_dual_approval_in_prod" :size="13" />
                    <X v-else :size="13" />
                    {{ activePolicy.require_dual_approval_in_prod ? "开启" : "关闭" }}
                  </span>
                </div>
                <div class="switch-item">
                  <span class="tertiary">L3/L4 强制脱敏</span>
                  <span class="switch-state" :class="{ 'is-on': activePolicy.require_pii_masking }">
                    <Check v-if="activePolicy.require_pii_masking" :size="13" />
                    <X v-else :size="13" />
                    {{ activePolicy.require_pii_masking ? "开启" : "关闭" }}
                  </span>
                </div>
                <div class="switch-item">
                  <span class="tertiary">拦截 DDL/DML</span>
                  <span class="switch-state" :class="{ 'is-on': activePolicy.block_ddl_dml }">
                    <Check v-if="activePolicy.block_ddl_dml" :size="13" />
                    <X v-else :size="13" />
                    {{ activePolicy.block_ddl_dml ? "开启" : "关闭" }}
                  </span>
                </div>
                <div class="switch-item">
                  <span class="tertiary">Dev 低敏直通</span>
                  <span class="switch-state" :class="{ 'is-on': activePolicy.allow_dev_auto_approve }">
                    <Check v-if="activePolicy.allow_dev_auto_approve" :size="13" />
                    <X v-else :size="13" />
                    {{ activePolicy.allow_dev_auto_approve ? "允许" : "关闭" }}
                  </span>
                </div>
              </div>

              <div class="policy-rationale">变更说明：{{ activePolicy.rationale }}</div>
            </div>

            <div>
              <div class="sub-label">历史策略版本 ({{ policies.length }})</div>
              <div class="policy-timeline">
                <div v-for="p in policies" :key="p.id" class="pt-item">
                  <div class="row">
                    <span class="mono strong-cell">v{{ p.policy_version }}</span>
                    <UiStatus :status="p.status" />
                    <span class="tabular muted">
                      上限 {{ formatPercent(p.max_reject_ratio_cap, 0) }}
                    </span>
                  </div>
                  <div class="pt-desc">{{ p.rationale }}</div>
                  <UiTime :value="p.created_at" />
                </div>
              </div>
            </div>
          </div>
        </UiCard>

        <!-- Evidence Ledger Card -->
        <UiCard
          title="不可篡改证据账本 (Evidence Ledger)"
          subtitle="SHA256 链式哈希 + Ed25519 平台签名，点击区块查看完整载荷"
        >
          <div class="stack">
            <div
              v-if="ledgerCheck"
              class="verify-banner"
              :class="ledgerCheck.valid ? 'is-valid' : 'is-broken'"
            >
              <div class="row">
                <ShieldCheck v-if="ledgerCheck.valid" :size="17" />
                <ShieldAlert v-else :size="17" />
                <strong>
                  {{
                    ledgerCheck.valid
                      ? `${formatNumber(ledgerCheck.total_entries)} 个区块哈希链与签名验证通过`
                      : `哈希链校验失败 · 断点 seq #${ledgerCheck.broken_at_seq ?? "?"}`
                  }}
                </strong>
              </div>
              <UiHash v-if="ledgerCheck.head_hash" :value="ledgerCheck.head_hash" prefix="Head" />
            </div>

            <UiEmpty
              v-if="reversedLedger.length === 0"
              compact
              title="证据账本为空"
              description="当项目内产生审批、Commit、策略升级或轮转等关键事件时，将写入防篡改区块。"
            />

            <div v-else class="ledger-chain">
              <button
                v-for="(entry, idx) in reversedLedger"
                :key="entry.seq_no"
                type="button"
                class="ledger-block"
                @click="selectedBlock = entry"
              >
                <div class="chain-rail" aria-hidden="true">
                  <span class="rail-dot" />
                  <span v-if="idx < reversedLedger.length - 1" class="rail-line" />
                </div>

                <div class="block-body">
                  <div class="row-between">
                    <div class="row">
                      <span class="seq-tag mono tabular">#{{ entry.seq_no }}</span>
                      <UiBadge :tone="getEventMeta(String(entry.event_type)).tone">
                        {{ getEventMeta(String(entry.event_type)).label }}
                      </UiBadge>
                    </div>
                    <UiTime :value="entry.timestamp_iso || entry.created_at" />
                  </div>
                  <div class="block-meta">
                    <span class="mono muted">{{ entry.actor_username }}</span>
                    <span class="tertiary">·</span>
                    <span class="mono tertiary">{{ entry.resource_type }} #{{ entry.resource_id }}</span>
                    <UiHash :value="String(entry.block_hash)" />
                  </div>
                </div>
              </button>
            </div>

            <!-- Collapsible Ed25519 Public Key -->
            <div class="pubkey-box">
              <button
                type="button"
                class="pubkey-toggle"
                :aria-expanded="pubKeyExpanded"
                @click="pubKeyExpanded = !pubKeyExpanded"
              >
                <span class="row">
                  <ChevronDown v-if="pubKeyExpanded" :size="14" />
                  <ChevronRight v-else :size="14" />
                  <KeyRound :size="14" />
                  <span>平台 Ed25519 公钥（外部独立审计验签）</span>
                </span>
              </button>
              <div v-if="pubKeyExpanded" class="pubkey-body">
                <UiCode
                  title="Ed25519 Public Key (PEM)"
                  language="text"
                  :code="publicKeyPem"
                  :show-line-numbers="false"
                  max-height="160px"
                />
              </div>
            </div>
          </div>
        </UiCard>
      </div>
    </template>

    <!-- Policy Evolution Drawer -->
    <UiDrawer
      :open="policyDrawerOpen"
      title="发布新安全策略版本"
      subtitle="仅 Security Checker 可变更，发布后立即归档旧策略并签名写入证据账本"
      width="480px"
      @close="policyDrawerOpen = false"
    >
      <form id="policy-form" class="stack" @submit.prevent="handleEvolvePolicy">
        <UiField
          label="最大允许错误分流比例上限 (0.05 – 0.50)"
          hint="运行时拒绝率超过此值将触发硬中断熔断"
          required
        >
          <UiInput
            v-model="policyForm.max_reject_ratio_cap"
            type="number"
            step="0.05"
            min="0.05"
            max="0.5"
            mono
          />
        </UiField>

        <UiField label="安全控制开关">
          <div class="stack-sm">
            <UiCheckbox v-model="policyForm.require_dual_approval_in_prod" label="生产环境强制四眼双审" />
            <UiCheckbox v-model="policyForm.require_pii_masking" label="强制 L3/L4 敏感 PII 脱敏" />
            <UiCheckbox v-model="policyForm.block_ddl_dml" label="拦截非只读 DDL/DML 语句" />
            <UiCheckbox v-model="policyForm.allow_dev_auto_approve" label="允许开发环境低敏变更直通" />
          </div>
        </UiField>

        <UiField label="策略变更说明" required>
          <UiInput v-model="policyForm.rationale" placeholder="记录此次策略调整依据" required />
        </UiField>
      </form>

      <template #footer>
        <UiButton variant="ghost" @click="policyDrawerOpen = false">取消</UiButton>
        <UiButton type="submit" form="policy-form" variant="primary" :loading="busy">
          签发并发布策略
        </UiButton>
      </template>
    </UiDrawer>

    <!-- Ledger Block Inspector Drawer -->
    <UiDrawer
      :open="Boolean(selectedBlock)"
      :title="`证据区块 #${selectedBlock?.seq_no ?? ''} · ${getEventMeta(String(selectedBlock?.event_type || '')).label}`"
      :subtitle="selectedBlock ? `${selectedBlock.event_type} · ${selectedBlock.timestamp_iso || ''}` : ''"
      width="560px"
      @close="selectedBlock = null"
    >
      <div v-if="selectedBlock" class="stack">
        <div class="block-kv">
          <div class="kv-row">
            <span class="tertiary">操作主体</span>
            <span class="mono">{{ selectedBlock.actor_username }}</span>
          </div>
          <div class="kv-row">
            <span class="tertiary">受影响资源</span>
            <span class="mono">{{ selectedBlock.resource_type }} #{{ selectedBlock.resource_id }}</span>
          </div>
          <div class="kv-row">
            <span class="tertiary">前置哈希 (prev_hash)</span>
            <UiHash :value="String(selectedBlock.prev_hash || '')" />
          </div>
          <div class="kv-row">
            <span class="tertiary">区块哈希 (block_hash)</span>
            <UiHash :value="String(selectedBlock.block_hash || '')" />
          </div>
          <div v-if="selectedBlock.artifact_sha256" class="kv-row">
            <span class="tertiary">关联制品 SHA256</span>
            <UiHash :value="String(selectedBlock.artifact_sha256)" />
          </div>
        </div>

        <UiCode
          title="Payload JSON"
          language="json"
          :code="JSON.stringify(selectedBlock.payload_json || {}, null, 2)"
          max-height="260px"
        />

        <UiCode
          title="Ed25519 Signature"
          language="text"
          :code="String(selectedBlock.signature || '')"
          :show-line-numbers="false"
          max-height="120px"
        />
      </div>
    </UiDrawer>
  </div>
</template>

<style scoped>
.bench-top-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--space-3);
}

@media (max-width: 1180px) {
  .bench-top-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.layer-card {
  padding: var(--space-4);
  border-radius: var(--radius-card);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 8px;
}

.layer-name {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.layer-stat {
  font-size: var(--text-md);
  font-weight: 600;
  color: var(--text-primary);
}

.layer-bar {
  height: 5px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-subtle);
  overflow: hidden;
}

.layer-fill {
  height: 100%;
  background-color: var(--success);
}

.layer-desc {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.cases-table-wrap {
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  overflow-x: auto;
}

.cases-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-xs);
}

.cases-table th {
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
  font-weight: 600;
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
}

.cases-table td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--border);
}

.case-row {
  cursor: pointer;
}

.case-row:hover td {
  background-color: var(--bg-subtle);
}

.case-title {
  color: var(--text-primary);
  font-weight: 500;
}

.result-cell {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-weight: 600;
  font-family: var(--font-mono);
}

.result-cell.is-pass {
  color: var(--success);
}

.result-cell.is-fail {
  color: var(--danger);
}

.case-detail-row td {
  background-color: var(--bg-app);
}

.case-detail {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 2px 6px;
}

.detail-text {
  color: var(--text-primary);
}

.gov-grid {
  display: grid;
  grid-template-columns: 1fr 1.2fr;
  gap: var(--space-4);
  align-items: start;
}

@media (max-width: 1024px) {
  .gov-grid {
    grid-template-columns: 1fr;
  }
}

.active-policy-card {
  padding: 14px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.policy-ico {
  color: var(--accent);
}

.policy-switches {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.switch-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 8px;
  border-radius: var(--radius-control);
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  font-size: var(--text-xs);
}

.switch-state {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--text-tertiary);
}

.switch-state.is-on {
  color: var(--success);
  font-weight: 500;
}

.policy-rationale {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.sub-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 8px;
}

.policy-timeline {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 240px;
  overflow-y: auto;
}

.pt-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
}

.strong-cell {
  font-weight: 600;
}

.pt-desc {
  flex: 1;
  font-size: var(--text-xs);
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.verify-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  font-size: var(--text-xs);
}

.verify-banner.is-valid {
  background-color: var(--success-soft);
  border: 1px solid var(--success-border);
  color: var(--success);
}

.verify-banner.is-broken {
  background-color: var(--danger-soft);
  border: 1px solid var(--danger-border);
  color: var(--danger);
}

.ledger-chain {
  display: flex;
  flex-direction: column;
  max-height: 360px;
  overflow-y: auto;
  padding-right: 4px;
}

.ledger-block {
  width: 100%;
  display: flex;
  align-items: stretch;
  gap: 10px;
  padding: 0;
  border: none;
  background: transparent;
  cursor: pointer;
  text-align: left;
}

.chain-rail {
  width: 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  flex-shrink: 0;
  padding-top: 12px;
}

.rail-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background-color: var(--accent);
  flex-shrink: 0;
}

.rail-line {
  width: 1px;
  flex: 1;
  background-color: var(--border-strong);
  margin-top: 4px;
}

.block-body {
  flex: 1;
  min-width: 0;
  margin-bottom: 8px;
  padding: 9px 11px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: border-color var(--dur-ui) var(--ease-ui), background-color var(--dur-ui) var(--ease-ui);
}

.ledger-block:hover .block-body {
  border-color: var(--accent-border);
  background-color: var(--bg-subtle);
}

.seq-tag {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.block-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: var(--text-xs);
}

.pubkey-box {
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  background-color: var(--bg-app);
  overflow: hidden;
}

.pubkey-toggle {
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

.pubkey-toggle:hover {
  color: var(--text-primary);
}

.pubkey-body {
  padding: 10px;
}

.block-kv {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-app);
}

.kv-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: var(--text-xs);
}
</style>
