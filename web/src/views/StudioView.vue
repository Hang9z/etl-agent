<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  ApiError,
  api,
  type DataConnection,
  type DesignSession,
  type MetadataProfile,
  type PipelineItem,
  type PipelineVersion,
} from "../api/client";
import DagGraph from "../components/DagGraph.vue";
import { useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const router = useRouter();

const connections = ref<DataConnection[]>([]);
const profiles = ref<MetadataProfile[]>([]);
const sessions = ref<DesignSession[]>([]);
const pipelines = ref<PipelineItem[]>([]);
const versions = ref<PipelineVersion[]>([]);

const currentSession = ref<DesignSession | null>(null);
const activeTab = ref<"dag" | "diff" | "hocon" | "gate">("dag");
const busy = ref(false);
const notice = ref("");
const errorMsg = ref("");

const form = ref({
  pipeline_name: "order-user-wide-sync",
  user_prompt: "将 MySQL 的 orders 订单表和 users 用户表增量汇总到 Doris 宽表 dws_order_user_wide",
  source_connection_id: 0,
  target_connection_id: 0,
  source_profile_ids: [] as number[],
  target_profile_id: null as number | null,
});

const clarifyAnswers = ref<Record<string, string>>({});
const diffFrom = ref(1);
const diffTo = ref(2);
const versionDiffResult = ref<Record<string, any> | null>(null);

async function loadAll() {
  const pid = auth.activeProjectId;
  const [conns, profs, sess, pipes] = await Promise.all([
    api.listConnections(pid),
    api.listProfiles(pid),
    api.listSessions(pid),
    api.listPipelines(pid),
  ]);
  connections.value = conns;
  profiles.value = profs;
  sessions.value = sess;
  pipelines.value = pipes;
  if (!form.value.source_connection_id && conns.length > 0) {
    form.value.source_connection_id = conns[0].id;
    form.value.target_connection_id = conns[conns.length > 1 ? 1 : 0].id;
  }
  if (!currentSession.value && sess.length > 0) {
    currentSession.value = sess[0];
  }
  if (pipes.length > 0) {
    versions.value = await api.listVersions(pid, pipes[0].id);
  }
}

async function handleStart() {
  errorMsg.value = "";
  notice.value = "";
  busy.value = true;
  try {
    const ds = await api.startSession(auth.activeProjectId, {
      ...form.value,
      source_profile_ids: form.value.source_profile_ids,
      target_profile_id: form.value.target_profile_id,
    });
    currentSession.value = ds;
    clarifyAnswers.value = {};
    for (const q of ds.pending_interrupt?.questions || []) {
      clarifyAnswers.value[q.field] = q.default_value || (q.options[0] ?? "");
    }
    notice.value = ds.status === "interrupted" ? "LangGraph 触发中断，请确认缺失参数后恢复" : "方案与 HOCON 生成完成";
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleResume() {
  if (!currentSession.value) return;
  errorMsg.value = "";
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
    notice.value = "已从 PostgreSQL Checkpoint 恢复并完成门禁校验";
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleFreeze() {
  if (!currentSession.value) return;
  errorMsg.value = "";
  busy.value = true;
  try {
    const ver = await api.freezeSession(auth.activeProjectId, currentSession.value.id);
    notice.value = `已冻结不可变版本 v${ver.version_no} (SHA256: ${ver.artifact_sha256.slice(0, 16)}...)`;
    await loadAll();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    busy.value = false;
  }
}

async function handleCreatePrep(versionId: number) {
  errorMsg.value = "";
  try {
    const prep = await api.createPreparation(auth.activeProjectId, versionId);
    notice.value = `已提交 Prepare 准备单 #${prep.id} (${prep.risk_level})，即将跳转审批控制台`;
    setTimeout(() => router.push("/operations"), 600);
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  }
}

async function handleLoadVersions(pipeId: number) {
  versions.value = await api.listVersions(auth.activeProjectId, pipeId);
}

async function handleDiff(pipeId: number) {
  errorMsg.value = "";
  try {
    versionDiffResult.value = await api.diffVersions(
      auth.activeProjectId,
      pipeId,
      diffFrom.value,
      diffTo.value
    );
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  }
}

onMounted(loadAll);
watch(() => auth.activeProjectId, loadAll);
</script>

<template>
  <div class="stack">
    <div>
      <h2 style="margin: 0">Pipeline Studio（设计与生成工作台）</h2>
      <div class="muted">自然语言解析 · LangGraph 中断澄清与 Checkpoint 恢复 · 确定性静态门禁 · 不可变 SHA256 版本冻结</div>
    </div>

    <div v-if="notice" class="alert alert-ok">{{ notice }}</div>
    <div v-if="errorMsg" class="alert alert-danger">{{ errorMsg }}</div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">1. 需求输入与源/目标选择</h3>
        </div>
        <div class="stack">
          <div>
            <label class="muted">流水线名称</label>
            <input v-model="form.pipeline_name" class="input" />
          </div>
          <div>
            <label class="muted">自然语言集成需求</label>
            <textarea v-model="form.user_prompt" class="textarea" rows="3" />
          </div>
          <div class="grid grid-2">
            <div>
              <label class="muted">源端连接</label>
              <select v-model="form.source_connection_id" class="select">
                <option v-for="c in connections" :key="c.id" :value="c.id">{{ c.name }} ({{ c.source_type }})</option>
              </select>
            </div>
            <div>
              <label class="muted">目标端连接</label>
              <select v-model="form.target_connection_id" class="select">
                <option v-for="c in connections" :key="c.id" :value="c.id">{{ c.name }} ({{ c.source_type }})</option>
              </select>
            </div>
          </div>
          <div>
            <label class="muted">源端元数据 Profiles（多选）</label>
            <div class="row" style="margin-top: 6px">
              <label v-for="p in profiles" :key="p.id" class="badge badge-info" style="cursor: pointer">
                <input v-model="form.source_profile_ids" type="checkbox" :value="p.id" />
                #{{ p.id }} {{ p.asset_name }}
              </label>
            </div>
          </div>
          <div>
            <label class="muted">目标端元数据 Profile</label>
            <select v-model="form.target_profile_id" class="select">
              <option :value="null">不指定（仅源端推导）</option>
              <option v-for="p in profiles" :key="p.id" :value="p.id">#{{ p.id }} {{ p.asset_name }}</option>
            </select>
          </div>
          <button class="btn btn-primary" :disabled="busy || form.source_profile_ids.length === 0" @click="handleStart">
            {{ busy ? "DeepSeek + LangGraph 编排中..." : "发起 LangGraph 生成" }}
          </button>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">2. LangGraph 状态机对话与澄清交互</h3>
          <select
            v-if="sessions.length"
            class="select"
            style="width: auto"
            :value="currentSession?.id"
            @change="currentSession = sessions.find((s) => s.id === Number(($event.target as HTMLSelectElement).value)) || null"
          >
            <option v-for="s in sessions" :key="s.id" :value="s.id">
              Session #{{ s.id }} ({{ s.status }})
            </option>
          </select>
        </div>

        <div v-if="currentSession" class="stack">
          <div class="row" style="justify-content: space-between">
            <span class="muted">Thread: {{ currentSession.thread_id }}</span>
            <span
              class="badge"
              :class="
                currentSession.status === 'ready_to_freeze' || currentSession.status === 'frozen'
                  ? 'badge-ok'
                  : currentSession.status === 'interrupted'
                  ? 'badge-warn'
                  : 'badge-danger'
              "
            >
              {{ currentSession.status }}
            </span>
          </div>

          <div v-if="currentSession.status === 'interrupted' && currentSession.pending_interrupt?.questions" class="alert alert-warn">
            <strong>需要补充关键治理想法才能继续：</strong>
            <div class="stack" style="margin-top: 10px">
              <div v-for="q in currentSession.pending_interrupt.questions" :key="q.field">
                <label class="muted">{{ q.question }}</label>
                <select v-if="q.options?.length" v-model="clarifyAnswers[q.field]" class="select">
                  <option v-for="opt in q.options" :key="opt" :value="opt">{{ opt }}</option>
                </select>
                <input v-else v-model="clarifyAnswers[q.field]" class="input" />
              </div>
              <button class="btn btn-primary btn-sm" :disabled="busy" @click="handleResume">提交澄清并从 Checkpoint 恢复</button>
            </div>
          </div>

          <div class="stack" style="max-height: 220px; overflow-y: auto">
            <div v-for="m in currentSession.messages" :key="m.id" class="card" style="padding: 10px">
              <div class="muted">{{ m.role }}</div>
              <div style="white-space: pre-wrap">{{ m.content }}</div>
            </div>
          </div>

          <div class="row">
            <button
              class="btn btn-emerald"
              :disabled="busy || !currentSession.gate_report?.passed"
              @click="handleFreeze"
            >
              冻结不可变版本 (SHA256)
            </button>
            <span v-if="currentSession.repair_history.length" class="badge badge-warn">
              自动修复 {{ currentSession.repair_history.length }} 轮
            </span>
          </div>
        </div>
        <div v-else class="muted">发起会话后可在此查看 LangGraph 状态机流转。</div>
      </div>
    </div>

    <div v-if="currentSession?.current_plan" class="card">
      <div class="tabs">
        <button class="tab-btn" :class="{ active: activeTab === 'dag' }" @click="activeTab = 'dag'">DAG 拓扑图</button>
        <button class="tab-btn" :class="{ active: activeTab === 'diff' }" @click="activeTab = 'diff'">字段映射与脱敏前后对比</button>
        <button class="tab-btn" :class="{ active: activeTab === 'hocon' }" @click="activeTab = 'hocon'">SeaTunnel HOCON 配置</button>
        <button class="tab-btn" :class="{ active: activeTab === 'gate' }" @click="activeTab = 'gate'">确定性静态门禁 (8项)</button>
      </div>

      <DagGraph
        v-if="activeTab === 'dag'"
        :nodes="currentSession.current_plan.dag_nodes || []"
        :edges="currentSession.current_plan.dag_edges || []"
      />

      <div v-else-if="activeTab === 'diff'" class="table-wrap">
        <table>
          <thead>
            <tr><th>源表.字段</th><th>源类型</th><th>目标字段</th><th>目标类型</th><th>敏感等级</th><th>脱敏前</th><th>脱敏后</th></tr>
          </thead>
          <tbody>
            <tr v-for="d in currentSession.field_diff" :key="`${d.source_table}-${d.target_column}`">
              <td>{{ d.source_table }}.{{ d.source_column }}</td>
              <td>{{ d.source_type }}</td>
              <td><strong>{{ d.target_column }}</strong></td>
              <td>{{ d.target_type }}</td>
              <td><span class="badge badge-purple">{{ d.sensitivity_level }}</span></td>
              <td>{{ d.masking_before }}</td>
              <td><span class="badge badge-ok">{{ d.masking_after }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>

      <pre v-else-if="activeTab === 'hocon'" class="code-block">{{ currentSession.current_hocon }}</pre>

      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr><th>规则码</th><th>结果</th><th>说明</th></tr>
          </thead>
          <tbody>
            <tr v-for="c in currentSession.gate_report?.checks || []" :key="c.rule_code">
              <td><strong>{{ c.rule_code }}</strong></td>
              <td>
                <span class="badge" :class="c.passed ? 'badge-ok' : 'badge-danger'">
                  {{ c.passed ? "PASS" : "BLOCK" }}
                </span>
              </td>
              <td>{{ c.message }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <h3 class="card-title">3. 不可变版本仓库与双版本 Diff</h3>
        <div class="row" v-if="pipelines.length">
          <select class="select" style="width: auto" @change="handleLoadVersions(Number(($event.target as HTMLSelectElement).value))">
            <option v-for="p in pipelines" :key="p.id" :value="p.id">{{ p.name }} (v{{ p.latest_version_no }})</option>
          </select>
          <input v-model.number="diffFrom" type="number" min="1" class="input" style="width: 66px" />
          <span>vs</span>
          <input v-model.number="diffTo" type="number" min="1" class="input" style="width: 66px" />
          <button class="btn btn-sm" @click="handleDiff(pipelines[0].id)">对比版本 Diff</button>
        </div>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>版本</th><th>SHA256 摘要</th><th>最高敏感度</th><th>调度 Cron</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="v in versions" :key="v.id">
              <td><span class="badge badge-info">v{{ v.version_no }}</span></td>
              <td><code>{{ v.artifact_sha256.slice(0, 20) }}...</code></td>
              <td><span class="badge badge-purple">{{ v.max_sensitivity_level }}</span></td>
              <td>{{ v.schedule_cron }}</td>
              <td>
                <button class="btn btn-sm btn-primary" @click="handleCreatePrep(v.id)">提交 Prepare 审批</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <pre v-if="versionDiffResult" class="code-block" style="margin-top: 12px">{{
        JSON.stringify(versionDiffResult, null, 2)
      }}</pre>
    </div>
  </div>
</template>
