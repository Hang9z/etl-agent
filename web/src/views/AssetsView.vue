<script setup lang="ts">
import { onMounted, ref, watch } from "vue";
import { ApiError, api, type DataConnection, type MetadataProfile } from "../api/client";
import { useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const connections = ref<DataConnection[]>([]);
const profiles = ref<MetadataProfile[]>([]);
const selectedConnAssets = ref<string[]>([]);
const activeConnId = ref<number | null>(null);
const selectedProfile = ref<MetadataProfile | null>(null);
const notice = ref("");
const errorMsg = ref("");

const newConn = ref({
  name: "",
  source_type: "mysql",
  host: "127.0.0.1",
  port: 3306,
  user: "root",
  database: "shop_oltp",
  path: "samples/orders_users_sample.csv",
  secret: "",
  description: "",
});

async function loadData() {
  const pid = auth.activeProjectId;
  const [conns, profs] = await Promise.all([api.listConnections(pid), api.listProfiles(pid)]);
  connections.value = conns;
  profiles.value = profs;
  if (!selectedProfile.value && profs.length > 0) {
    selectedProfile.value = profs[0];
  }
}

async function handleCreateConnection() {
  errorMsg.value = "";
  notice.value = "";
  const cfg =
    newConn.value.source_type === "csv" || newConn.value.source_type === "sqlite"
      ? { path: newConn.value.path, user: newConn.value.user }
      : {
          host: newConn.value.host,
          port: Number(newConn.value.port),
          user: newConn.value.user,
          database: newConn.value.database,
        };
  try {
    await api.createConnection(auth.activeProjectId, {
      name: newConn.value.name,
      source_type: newConn.value.source_type,
      config: cfg,
      secret: newConn.value.secret || undefined,
      description: newConn.value.description,
    });
    notice.value = `连接 ${newConn.value.name} 创建成功（凭据已加密托管，零明文落库）`;
    newConn.value.name = "";
    newConn.value.secret = "";
    await loadData();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  }
}

async function handleTest(cid: number) {
  errorMsg.value = "";
  notice.value = "";
  try {
    const res = await api.testConnection(auth.activeProjectId, cid);
    notice.value = `${res.ok ? "连通正常" : "连通失败"}: ${res.message}`;
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  }
}

async function handleListAssets(cid: number) {
  activeConnId.value = cid;
  errorMsg.value = "";
  try {
    selectedConnAssets.value = await api.listAssets(auth.activeProjectId, cid);
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  }
}

async function handleProfile(assetName: string) {
  if (!activeConnId.value) return;
  errorMsg.value = "";
  notice.value = "";
  try {
    const prof = await api.profileAsset(auth.activeProjectId, activeConnId.value, assetName);
    selectedProfile.value = prof;
    notice.value = `已完成只读脱敏探查：${assetName}（近似行数 ${prof.approx_row_count}）`;
    await loadData();
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  }
}

onMounted(loadData);
watch(() => auth.activeProjectId, loadData);
</script>

<template>
  <div class="stack">
    <div>
      <h2 style="margin: 0">数据源与资产管理页</h2>
      <div class="muted">异构数据源安全接入、只读元数据探查、L1–L4 敏感分级识别与采样零明文脱敏预览</div>
    </div>

    <div v-if="notice" class="alert alert-ok">{{ notice }}</div>
    <div v-if="errorMsg" class="alert alert-danger">{{ errorMsg }}</div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">新增受管数据源连接</h3>
        </div>
        <form class="stack" @submit.prevent="handleCreateConnection">
          <div class="grid grid-2">
            <div>
              <label class="muted">连接名称</label>
              <input v-model="newConn.name" class="input" placeholder="如 cloud_mysql_shop" required />
            </div>
            <div>
              <label class="muted">数据源类型</label>
              <select v-model="newConn.source_type" class="select">
                <option value="mysql">MySQL</option>
                <option value="doris">Apache Doris</option>
                <option value="postgresql">PostgreSQL</option>
                <option value="sqlite">SQLite</option>
                <option value="csv">CSV File</option>
              </select>
            </div>
          </div>

          <div v-if="newConn.source_type === 'csv' || newConn.source_type === 'sqlite'">
            <label class="muted">文件路径</label>
            <input v-model="newConn.path" class="input" />
          </div>
          <div v-else class="grid grid-2">
            <div>
              <label class="muted">Host</label>
              <input v-model="newConn.host" class="input" />
            </div>
            <div>
              <label class="muted">Port</label>
              <input v-model="newConn.port" type="number" class="input" />
            </div>
            <div>
              <label class="muted">Database</label>
              <input v-model="newConn.database" class="input" />
            </div>
            <div>
              <label class="muted">Username</label>
              <input v-model="newConn.user" class="input" />
            </div>
          </div>

          <div>
            <label class="muted">密码 / Token（服务端立刻加密存入 SecretProvider，前端与配置零明文）</label>
            <input v-model="newConn.secret" type="password" class="input" placeholder="可选" />
          </div>
          <button class="btn btn-primary" type="submit">保存加密连接</button>
        </form>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">已登记数据源连接 ({{ connections.length }})</h3>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>名称</th><th>类型</th><th>Secret 状态</th><th>操作</th></tr>
            </thead>
            <tbody>
              <tr v-for="c in connections" :key="c.id">
                <td>
                  <strong>{{ c.name }}</strong>
                  <div class="muted">{{ c.config.host || c.config.path || "" }}</div>
                </td>
                <td><span class="badge badge-info">{{ c.source_type }}</span></td>
                <td>
                  <span class="badge" :class="c.has_secret ? 'badge-ok' : 'badge-warn'">
                    {{ c.has_secret ? "Fernet/Vault 受管" : "无密码" }}
                  </span>
                </td>
                <td>
                  <div class="row">
                    <button class="btn btn-sm" @click="handleTest(c.id)">测连通</button>
                    <button class="btn btn-sm btn-primary" @click="handleListAssets(c.id)">拉取资产</button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="selectedConnAssets.length" style="margin-top: 14px">
          <div class="muted" style="margin-bottom: 6px">可探查表 / 资产列表（点击发起只读脱敏采样）：</div>
          <div class="row">
            <button
              v-for="asset in selectedConnAssets"
              :key="asset"
              class="btn btn-sm"
              @click="handleProfile(asset)"
            >
              探查 {{ asset }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <h3 class="card-title">只读元数据 Profile 与脱敏样本视图</h3>
        <select
          v-if="profiles.length"
          class="select"
          style="width: auto"
          :value="selectedProfile?.id"
          @change="selectedProfile = profiles.find((p) => p.id === Number(($event.target as HTMLSelectElement).value)) || null"
        >
          <option v-for="p in profiles" :key="p.id" :value="p.id">
            #{{ p.id }} {{ p.asset_name }} (约 {{ p.approx_row_count }} 行)
          </option>
        </select>
      </div>

      <div v-if="selectedProfile" class="grid grid-2">
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>字段名</th><th>类型</th><th>主键</th><th>敏感分级</th><th>PII 标签</th></tr>
            </thead>
            <tbody>
              <tr v-for="col in selectedProfile.schema_columns" :key="col.name">
                <td><strong>{{ col.name }}</strong></td>
                <td>{{ col.data_type }}</td>
                <td>{{ col.is_primary_key ? "PK" : "-" }}</td>
                <td>
                  <span
                    class="badge"
                    :class="
                      col.sensitivity_level.startsWith('L4') || col.sensitivity_level.startsWith('L3')
                        ? 'badge-danger'
                        : 'badge-info'
                    "
                  >
                    {{ col.sensitivity_level }}
                  </span>
                </td>
                <td>{{ col.pii_tag || "-" }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div>
          <div class="muted" style="margin-bottom: 6px">脱敏样本（高敏列不可逆掩码，全链路无明文）：</div>
          <pre class="code-block">{{ JSON.stringify(selectedProfile.masked_samples, null, 2) }}</pre>
        </div>
      </div>
      <div v-else class="muted">请先在上方点击数据源的“拉取资产”并选择一个表进行只读探查。</div>
    </div>
  </div>
</template>
