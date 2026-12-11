<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import {
  Cloud,
  Database,
  EyeOff,
  FileSpreadsheet,
  FolderSearch,
  Globe,
  KeyRound,
  Lock,
  LockOpen,
  PlugZap,
  Plus,
  Search,
  ShieldAlert,
  Trash2,
} from "lucide-vue-next";
import { ApiError, api, type DataConnection, type MetadataProfile } from "../api/client";
import { useAuthStore } from "../stores/auth";
import { useToastStore } from "../stores/toast";
import { formatNumber } from "../utils/format";
import { SOURCE_TYPE_META } from "../utils/labels";
import { hasAnyRole, hasRole } from "../utils/types";
import UiBadge from "../components/ui/UiBadge.vue";
import UiButton from "../components/ui/UiButton.vue";
import UiCard from "../components/ui/UiCard.vue";
import UiDialog from "../components/ui/UiDialog.vue";
import UiDrawer from "../components/ui/UiDrawer.vue";
import UiEmpty from "../components/ui/UiEmpty.vue";
import UiField from "../components/ui/UiField.vue";
import UiInput from "../components/ui/UiInput.vue";
import UiSelect from "../components/ui/UiSelect.vue";
import UiSensitivityTag from "../components/ui/UiSensitivityTag.vue";
import UiSkeleton from "../components/ui/UiSkeleton.vue";
import UiTable, { type TableColumn } from "../components/ui/UiTable.vue";
import UiTime from "../components/ui/UiTime.vue";

const auth = useAuthStore();
const toast = useToastStore();

const connections = ref<DataConnection[]>([]);
const profiles = ref<MetadataProfile[]>([]);
const selectedConnAssets = ref<string[]>([]);
const activeConnId = ref<number | null>(null);
const selectedProfile = ref<MetadataProfile | null>(null);

const searchQuery = ref("");
const loading = ref(false);
const assetsLoading = ref(false);
const busy = ref(false);
const loadError = ref("");

const createDrawerOpen = ref(false);
const createStep = ref<1 | 2>(1);
const rotateDialogConn = ref<DataConnection | null>(null);
const deleteDialogConn = ref<DataConnection | null>(null);
const rotateForm = ref({ new_secret: "", reason: "操作员定期轮转数据源凭据" });

const canMutateConn = computed(() => hasAnyRole(auth.activeRoles, ["maker", "operator"]));
const canRotateSecret = computed(() => hasRole(auth.activeRoles, "operator"));

const newConn = ref({
  name: "",
  source_type: "mysql",
  host: "127.0.0.1",
  port: 3306,
  user: "root",
  database: "shop_oltp",
  path: "samples/orders_users_sample.csv",
  endpoint_url: "http://127.0.0.1:9000",
  bucket: "etl-raw",
  prefix: "",
  access_key: "",
  local_root: "",
  url: "https://api.example.com/v1/orders",
  secret: "",
  description: "",
});

const sourceTypeGroups = [
  {
    key: "database",
    title: "关系与分析型数据库",
    types: ["mysql", "doris", "postgresql", "clickhouse", "oracle", "sqlite"],
  },
  {
    key: "file",
    title: "文件与对象存储",
    types: ["csv", "excel", "json", "parquet", "s3"],
  },
  {
    key: "api",
    title: "API 接口",
    types: ["rest_api"],
  },
];

const isFileSource = computed(() =>
  ["csv", "excel", "json", "parquet", "sqlite"].includes(newConn.value.source_type)
);
const isS3Source = computed(() => newConn.value.source_type === "s3");
const isRestSource = computed(() => newConn.value.source_type === "rest_api");

watch(
  () => newConn.value.source_type,
  (stype) => {
    const portMap: Record<string, number> = {
      mysql: 3306,
      doris: 9030,
      postgresql: 5432,
      clickhouse: 8123,
      oracle: 1521,
    };
    if (stype in portMap) {
      newConn.value.port = portMap[stype];
    }
  }
);

const filteredConnections = computed(() => {
  const q = searchQuery.value.trim().toLowerCase();
  if (!q) return connections.value;
  return connections.value.filter(
    (c) =>
      c.name.toLowerCase().includes(q) ||
      c.source_type.toLowerCase().includes(q) ||
      connLocation(c).toLowerCase().includes(q)
  );
});

const activeConn = computed(
  () => connections.value.find((c) => c.id === activeConnId.value) || null
);

function connLocation(c: DataConnection): string {
  const cfg = c.config || {};
  if (cfg.host) return `${cfg.host}${cfg.port ? `:${cfg.port}` : ""}${cfg.database ? `/${cfg.database}` : ""}`;
  return String(cfg.path || cfg.endpoint_url || cfg.url || c.description || "-");
}

function iconForSource(stype: string) {
  const group = SOURCE_TYPE_META[stype]?.group;
  if (group === "api") return Globe;
  if (stype === "s3") return Cloud;
  if (group === "file") return FileSpreadsheet;
  return Database;
}

const assetRows = computed(() =>
  selectedConnAssets.value.map((name) => ({ name }))
);

const assetColumns: TableColumn[] = [
  { key: "name", label: "表 / 资产名称" },
  { key: "action", label: "只读探查", align: "right", width: "160px" },
];

const schemaColumns: TableColumn[] = [
  { key: "name", label: "字段名" },
  { key: "data_type", label: "数据类型" },
  { key: "is_primary_key", label: "主键", width: "70px" },
  { key: "sensitivity_level", label: "敏感分级", width: "120px" },
  { key: "pii_tag", label: "PII 标签", width: "110px" },
];

const sampleColumns = computed<TableColumn[]>(() => {
  if (!selectedProfile.value || !selectedProfile.value.masked_samples?.length) {
    return [];
  }
  const keys = Object.keys(selectedProfile.value.masked_samples[0]);
  return keys.map((k) => ({ key: k, label: k }));
});

const sensitiveColMap = computed(() => {
  const map = new Map<string, boolean>();
  for (const col of selectedProfile.value?.schema_columns || []) {
    const isSens =
      col.sensitivity_level.startsWith("L4") ||
      col.sensitivity_level.startsWith("L3") ||
      Boolean(col.pii_tag);
    map.set(col.name, isSens);
  }
  return map;
});

function isMaskedValue(colKey: string, val: unknown): boolean {
  if (sensitiveColMap.value.get(colKey)) return true;
  const s = String(val ?? "");
  return s.includes("***") || s.includes("MASK") || s.includes("[REDACTED]");
}

async function loadData() {
  loading.value = true;
  loadError.value = "";
  const pid = auth.activeProjectId;
  try {
    const [conns, profs] = await Promise.all([api.listConnections(pid), api.listProfiles(pid)]);
    connections.value = conns;
    profiles.value = profs;

    if (conns.length > 0) {
      if (!activeConnId.value || !conns.some((c) => c.id === activeConnId.value)) {
        activeConnId.value = conns[0].id;
        selectedConnAssets.value = [];
      }
    } else {
      activeConnId.value = null;
      selectedConnAssets.value = [];
    }

    if (profs.length > 0) {
      if (!selectedProfile.value || !profs.some((p) => p.id === selectedProfile.value!.id)) {
        selectedProfile.value = profs[0];
      } else {
        selectedProfile.value = profs.find((p) => p.id === selectedProfile.value!.id) || profs[0];
      }
    } else {
      selectedProfile.value = null;
    }
  } catch (err) {
    loadError.value = err instanceof ApiError ? err.detail : String(err);
    toast.error(err, "加载数据源失败");
  } finally {
    loading.value = false;
  }
}

function openCreateDrawer() {
  createStep.value = 1;
  createDrawerOpen.value = true;
}

function selectConn(cid: number) {
  if (activeConnId.value !== cid) {
    activeConnId.value = cid;
    selectedConnAssets.value = [];
  }
}

async function handleCreateConnection() {
  busy.value = true;
  const st = newConn.value.source_type;
  let cfg: Record<string, unknown>;
  if (isFileSource.value) {
    cfg = { path: newConn.value.path, user: newConn.value.user };
  } else if (isS3Source.value) {
    cfg = {
      endpoint_url: newConn.value.endpoint_url,
      bucket: newConn.value.bucket,
      prefix: newConn.value.prefix,
      access_key: newConn.value.access_key,
      ...(newConn.value.local_root ? { local_root: newConn.value.local_root } : {}),
    };
  } else if (isRestSource.value) {
    cfg = { url: newConn.value.url };
  } else {
    cfg = {
      host: newConn.value.host,
      port: Number(newConn.value.port),
      user: newConn.value.user,
      database: newConn.value.database,
    };
  }
  try {
    const created = await api.createConnection(auth.activeProjectId, {
      name: newConn.value.name,
      source_type: st,
      config: cfg,
      secret: newConn.value.secret || undefined,
      description: newConn.value.description,
    });
    toast.success(`连接「${created.name}」已创建`, "凭据已加密托管，零明文落库");
    newConn.value.name = "";
    newConn.value.secret = "";
    newConn.value.description = "";
    createDrawerOpen.value = false;
    activeConnId.value = created.id;
    selectedConnAssets.value = [];
    await loadData();
  } catch (err) {
    toast.error(err, "创建连接失败");
  } finally {
    busy.value = false;
  }
}

async function handleTest(cid: number) {
  busy.value = true;
  try {
    const res = await api.testConnection(auth.activeProjectId, cid);
    if (res.ok) {
      toast.success("连通测试通过", res.message);
    } else {
      toast.warning("连通测试异常", res.message);
    }
  } catch (err) {
    toast.error(err, "连通测试失败");
  } finally {
    busy.value = false;
  }
}

async function handleListAssets(cid: number) {
  activeConnId.value = cid;
  assetsLoading.value = true;
  try {
    selectedConnAssets.value = await api.listAssets(auth.activeProjectId, cid);
    toast.info(`已拉取 ${selectedConnAssets.value.length} 个可探查资产`);
  } catch (err) {
    toast.error(err, "拉取资产列表失败");
  } finally {
    assetsLoading.value = false;
  }
}

async function handleProfile(assetName: string) {
  if (!activeConnId.value) return;
  busy.value = true;
  try {
    const prof = await api.profileAsset(auth.activeProjectId, activeConnId.value, assetName);
    selectedProfile.value = prof;
    toast.success(
      `完成只读脱敏探查：${assetName}`,
      `近似行数 ${formatNumber(prof.approx_row_count)} 行`
    );
    await loadData();
  } catch (err) {
    toast.error(err, "资产探查失败");
  } finally {
    busy.value = false;
  }
}

async function handleRotateSecret() {
  if (!rotateDialogConn.value) return;
  busy.value = true;
  try {
    const res = await api.rotateConnectionSecret(
      auth.activeProjectId,
      rotateDialogConn.value.id,
      rotateForm.value.new_secret,
      rotateForm.value.reason
    );
    toast.success("凭据轮转成功", `${res.message} (账本区块 #${res.ledger_seq_no})`);
    rotateDialogConn.value = null;
    rotateForm.value.new_secret = "";
    await loadData();
  } catch (err) {
    toast.error(err, "凭据轮转失败");
  } finally {
    busy.value = false;
  }
}

async function confirmDeleteConnection() {
  if (!deleteDialogConn.value) return;
  const target = deleteDialogConn.value;
  busy.value = true;
  try {
    await api.deleteConnection(auth.activeProjectId, target.id);
    toast.success(`已删除连接「${target.name}」`);
    deleteDialogConn.value = null;
    if (activeConnId.value === target.id) {
      activeConnId.value = null;
      selectedConnAssets.value = [];
    }
    await loadData();
  } catch (err) {
    toast.error(err, "删除连接失败");
  } finally {
    busy.value = false;
  }
}

onMounted(loadData);
watch(() => auth.activeProjectId, loadData);
</script>

<template>
  <div class="stack">
    <header class="page-header">
      <div>
        <h1 class="page-title">数据源与资产</h1>
        <p class="page-subtitle">
          12 类异构数据源受管接入、只读脱敏探查、L1–L4 敏感分级与 Operator 凭据轮转
        </p>
      </div>
      <div class="page-actions">
        <UiButton
          variant="primary"
          size="sm"
          :icon="Plus"
          :disabled="!canMutateConn"
          disabled-reason="需要 maker 或 operator 角色才能新建数据源连接"
          @click="openCreateDrawer"
        >
          新建连接
        </UiButton>
      </div>
    </header>

    <UiSkeleton v-if="loading && connections.length === 0" variant="panel" />

    <UiEmpty
      v-else-if="loadError && connections.length === 0"
      :icon="ShieldAlert"
      title="加载数据源列表失败"
      :description="loadError"
    >
      <template #action>
        <UiButton variant="primary" size="sm" @click="loadData">重试</UiButton>
      </template>
    </UiEmpty>

    <div v-else class="assets-layout">
      <!-- Left Master List -->
      <aside class="conn-list-pane">
        <div class="list-toolbar">
          <div class="search-box">
            <Search :size="14" class="search-ico" />
            <input
              v-model="searchQuery"
              class="search-input"
              placeholder="搜索连接名、类型或地址…"
              aria-label="搜索数据源连接"
            />
          </div>
        </div>

        <UiEmpty
          v-if="filteredConnections.length === 0"
          compact
          :icon="Database"
          title="还没有匹配的数据源"
          description="新建一个连接开始只读元数据探查。"
        >
          <template #action>
            <UiButton
              size="sm"
              variant="primary"
              :disabled="!canMutateConn"
              disabled-reason="需要 maker 或 operator 角色"
              @click="openCreateDrawer"
            >
              新建连接
            </UiButton>
          </template>
        </UiEmpty>

        <div v-else class="conn-items">
          <button
            v-for="c in filteredConnections"
            :key="c.id"
            type="button"
            class="conn-item"
            :class="{ 'is-selected': activeConnId === c.id }"
            @click="selectConn(c.id)"
          >
            <div class="conn-ico">
              <component :is="iconForSource(c.source_type)" :size="16" />
            </div>
            <div class="conn-meta">
              <div class="conn-top">
                <span class="conn-name">{{ c.name }}</span>
                <span
                  class="secret-ico"
                  :class="{ 'has-secret': c.has_secret }"
                  :title="c.has_secret ? 'Fernet/Vault 加密受管凭据' : '无密码凭据'"
                >
                  <Lock v-if="c.has_secret" :size="12" />
                  <LockOpen v-else :size="12" />
                </span>
              </div>
              <div class="conn-sub">
                <span class="mono">{{ c.source_type }}</span>
                <span>·</span>
                <span class="truncate">{{ connLocation(c) }}</span>
              </div>
            </div>
          </button>
        </div>
      </aside>

      <!-- Right Detail Pane -->
      <section class="conn-detail-pane stack">
        <UiCard v-if="activeConn">
          <template #header>
            <div class="conn-detail-head">
              <div>
                <div class="row">
                  <h2 class="detail-name">{{ activeConn.name }}</h2>
                  <UiBadge tone="neutral" mono>{{ activeConn.source_type }}</UiBadge>
                  <UiBadge :tone="activeConn.has_secret ? 'success' : 'neutral'">
                    <Lock v-if="activeConn.has_secret" :size="11" />
                    <span>{{ activeConn.has_secret ? "Fernet/Vault 受管" : "无密码" }}</span>
                  </UiBadge>
                </div>
                <p class="muted mono" style="margin-top: 4px">{{ connLocation(activeConn) }}</p>
              </div>
            </div>
          </template>
          <template #actions>
            <UiButton
              size="sm"
              variant="secondary"
              :icon="PlugZap"
              :loading="busy"
              :disabled="!canMutateConn"
              disabled-reason="需要 maker 或 operator 角色才能测试连通"
              @click="handleTest(activeConn.id)"
            >
              测试连通
            </UiButton>
            <UiButton
              size="sm"
              variant="primary"
              :icon="FolderSearch"
              :loading="assetsLoading"
              @click="handleListAssets(activeConn.id)"
            >
              拉取资产
            </UiButton>
            <UiButton
              size="sm"
              variant="secondary"
              :icon="KeyRound"
              :disabled="!canRotateSecret"
              disabled-reason="需要 operator 角色才能执行凭据轮转"
              @click="rotateDialogConn = activeConn"
            >
              轮转凭据
            </UiButton>
            <UiButton
              size="sm"
              variant="danger"
              :icon="Trash2"
              :disabled="!canMutateConn"
              disabled-reason="需要 maker 或 operator 角色才能删除连接"
              @click="deleteDialogConn = activeConn"
            >
              删除
            </UiButton>
          </template>

          <div class="kv-grid">
            <div v-for="(val, key) in activeConn.config" :key="String(key)" class="kv-item">
              <span class="kv-k mono">{{ key }}</span>
              <span class="kv-v mono">{{ String(val ?? "-") }}</span>
            </div>
            <div class="kv-item">
              <span class="kv-k">创建时间</span>
              <span class="kv-v"><UiTime :value="activeConn.created_at" /></span>
            </div>
          </div>

          <div v-if="selectedConnAssets.length > 0" class="assets-table-wrap">
            <div class="sub-label">可探查资产 ({{ selectedConnAssets.length }})</div>
            <UiTable :columns="assetColumns" :rows="assetRows" row-key="name" dense>
              <template #cell-name="{ row }">
                <span class="mono">{{ row.name }}</span>
              </template>
              <template #cell-action="{ row }">
                <UiButton
                  size="sm"
                  variant="secondary"
                  :loading="busy"
                  :disabled="!canMutateConn"
                  disabled-reason="需要 maker 或 operator 角色才能发起探查"
                  @click="handleProfile(row.name)"
                >
                  发起只读探查
                </UiButton>
              </template>
            </UiTable>
          </div>
          <div v-else class="assets-hint">
            点击右上角「拉取资产」枚举当前连接下的数据表或文件资产，再执行只读脱敏探查。
          </div>
        </UiCard>

        <UiEmpty
          v-else
          :icon="Database"
          title="未选择数据源连接"
          description="从左侧列表选择一个连接，或新建一个受管数据源连接。"
        />

        <!-- Profile Schema & Masked Samples -->
        <UiCard
          title="只读元数据 Profile 与脱敏样本"
          :subtitle="
            selectedProfile
              ? `${selectedProfile.asset_name} · 近似 ${formatNumber(selectedProfile.approx_row_count)} 行`
              : 'L1-L4 自动敏感分级与高敏列不可逆掩码采样'
          "
        >
          <template #actions>
            <div v-if="profiles.length" class="row">
              <UiTime v-if="selectedProfile" :value="selectedProfile.profiled_at" />
              <UiSelect
                size="sm"
                aria-label="选择历史元数据 Profile"
                :model-value="selectedProfile?.id"
                style="width: 240px"
                @update:model-value="
                  selectedProfile =
                    profiles.find((p) => p.id === Number($event)) || null
                "
              >
                <option v-for="p in profiles" :key="p.id" :value="p.id">
                  #{{ p.id }} {{ p.asset_name }} (约 {{ formatNumber(p.approx_row_count) }} 行)
                </option>
              </UiSelect>
            </div>
          </template>

          <UiEmpty
            v-if="!selectedProfile"
            compact
            :icon="FolderSearch"
            title="暂无元数据 Profile"
            description="请先选择一个连接并拉取资产，点击任意表发起只读脱敏探查。"
          />

          <div v-else class="stack">
            <div>
              <div class="sub-label">Schema 与敏感分级 ({{ selectedProfile.schema_columns.length }} 列)</div>
              <UiTable
                :columns="schemaColumns"
                :rows="selectedProfile.schema_columns"
                row-key="name"
                dense
                max-height="260px"
              >
                <template #cell-name="{ value }">
                  <span class="mono strong-cell">{{ value }}</span>
                </template>
                <template #cell-data_type="{ value }">
                  <span class="mono muted">{{ value }}</span>
                </template>
                <template #cell-is_primary_key="{ value }">
                  <UiBadge v-if="value" tone="accent" mono>PK</UiBadge>
                  <span v-else class="tertiary">-</span>
                </template>
                <template #cell-sensitivity_level="{ value }">
                  <UiSensitivityTag :level="String(value)" />
                </template>
                <template #cell-pii_tag="{ value }">
                  <UiBadge v-if="value" tone="neutral" mono>{{ value }}</UiBadge>
                  <span v-else class="tertiary">-</span>
                </template>
              </UiTable>
            </div>

            <div>
              <div class="sub-label">
                脱敏采样样本（高敏列不可逆掩码，全链路无明文 · {{ selectedProfile.masked_samples.length }} 条）
              </div>
              <UiTable
                v-if="sampleColumns.length > 0"
                :columns="sampleColumns"
                :rows="selectedProfile.masked_samples"
                dense
                max-height="260px"
              >
                <template
                  v-for="col in sampleColumns"
                  :key="col.key"
                  #[`cell-${col.key}`]="{ value }"
                >
                  <span
                    v-if="isMaskedValue(col.key, value)"
                    class="masked-cell mono"
                    title="高敏字段已脱敏掩码"
                  >
                    <EyeOff :size="11" />
                    <span>{{ value ?? "-" }}</span>
                  </span>
                  <span v-else class="mono">{{ value ?? "-" }}</span>
                </template>
              </UiTable>
              <div v-else class="tertiary">该资产暂无样本记录。</div>
            </div>
          </div>
        </UiCard>
      </section>
    </div>

    <!-- 新建连接抽屉 -->
    <UiDrawer
      :open="createDrawerOpen"
      title="新建受管数据源连接"
      :subtitle="createStep === 1 ? '第一步：选择数据源类型（12 类异构连接器）' : '第二步：填写连接参数与加密凭据'"
      width="560px"
      @close="createDrawerOpen = false"
    >
      <div v-if="createStep === 1" class="stack">
        <div v-for="group in sourceTypeGroups" :key="group.key" class="type-group">
          <div class="sub-label">{{ group.title }}</div>
          <div class="type-grid">
            <button
              v-for="st in group.types"
              :key="st"
              type="button"
              class="type-tile"
              :class="{ 'is-selected': newConn.source_type === st }"
              @click="
                newConn.source_type = st;
                createStep = 2;
              "
            >
              <component :is="iconForSource(st)" :size="16" class="tile-ico" />
              <div class="tile-text">
                <span class="tile-name">{{ SOURCE_TYPE_META[st]?.label || st }}</span>
                <span class="tile-desc">{{ SOURCE_TYPE_META[st]?.desc || "" }}</span>
              </div>
            </button>
          </div>
        </div>
      </div>

      <form v-else id="create-conn-form" class="stack" @submit.prevent="handleCreateConnection">
        <div class="selected-type-bar">
          <div class="row">
            <component :is="iconForSource(newConn.source_type)" :size="15" />
            <span class="strong-cell">
              {{ SOURCE_TYPE_META[newConn.source_type]?.label || newConn.source_type }}
            </span>
            <UiBadge tone="neutral" mono>{{ newConn.source_type }}</UiBadge>
          </div>
          <UiButton size="sm" variant="ghost" @click="createStep = 1">更换类型</UiButton>
        </div>

        <UiField label="连接名称" required>
          <UiInput v-model="newConn.name" placeholder="例如 cloud_mysql_shop" required />
        </UiField>

        <template v-if="isFileSource">
          <UiField label="文件路径（相对项目根目录或绝对路径）" required>
            <UiInput v-model="newConn.path" mono required />
          </UiField>
        </template>

        <template v-else-if="isS3Source">
          <div class="grid-2">
            <UiField label="Endpoint URL" required>
              <UiInput v-model="newConn.endpoint_url" placeholder="http://127.0.0.1:9000" mono />
            </UiField>
            <UiField label="Bucket" required>
              <UiInput v-model="newConn.bucket" placeholder="etl-raw" mono />
            </UiField>
            <UiField label="Prefix（可选）">
              <UiInput v-model="newConn.prefix" mono />
            </UiField>
            <UiField label="Access Key（可选）">
              <UiInput v-model="newConn.access_key" mono />
            </UiField>
          </div>
          <UiField label="本地映射目录 local_root（可选）" hint="本地测试可填写样本文件目录">
            <UiInput v-model="newConn.local_root" mono />
          </UiField>
        </template>

        <template v-else-if="isRestSource">
          <UiField label="REST API Endpoint URL" required>
            <UiInput v-model="newConn.url" placeholder="https://api.example.com/v1/orders" mono />
          </UiField>
        </template>

        <template v-else>
          <div class="grid-2">
            <UiField label="Host" required>
              <UiInput v-model="newConn.host" mono />
            </UiField>
            <UiField label="Port" required>
              <UiInput v-model="newConn.port" type="number" mono />
            </UiField>
            <UiField label="Database / Service Name" required>
              <UiInput v-model="newConn.database" mono />
            </UiField>
            <UiField label="Username" required>
              <UiInput v-model="newConn.user" mono />
            </UiField>
          </div>
        </template>

        <UiField
          label="密码 / Token（可选）"
          hint="提交后立即加密，仅保存 ${SECRET_REF:...} 引用，前端与配置不留明文"
        >
          <UiInput v-model="newConn.secret" type="password" placeholder="留空表示无密码连接" />
        </UiField>

        <UiField label="描述备注">
          <UiInput v-model="newConn.description" placeholder="说明该数据源所属业务域与用途" />
        </UiField>
      </form>

      <template #footer>
        <UiButton variant="ghost" @click="createDrawerOpen = false">取消</UiButton>
        <UiButton
          v-if="createStep === 2"
          type="submit"
          form="create-conn-form"
          variant="primary"
          :loading="busy"
        >
          保存加密连接
        </UiButton>
      </template>
    </UiDrawer>

    <!-- 凭据轮转对话框 -->
    <UiDialog
      :open="Boolean(rotateDialogConn)"
      :title="`轮转数据源凭据 · ${rotateDialogConn?.name || ''}`"
      description="仅 Operator 可执行凭据轮转。新密码将立刻重新加密并签发 Evidence Ledger 审计存证。"
      confirm-label="确认轮转并存证"
      :loading="busy"
      :confirm-disabled="!rotateForm.new_secret.trim()"
      @close="rotateDialogConn = null"
      @confirm="handleRotateSecret"
    >
      <div class="stack">
        <UiField label="新密码 / Access Token" required>
          <UiInput v-model="rotateForm.new_secret" type="password" placeholder="输入新凭据" />
        </UiField>
        <UiField label="轮转原因" required>
          <UiInput v-model="rotateForm.reason" />
        </UiField>
      </div>
    </UiDialog>

    <!-- 删除确认对话框 -->
    <UiDialog
      :open="Boolean(deleteDialogConn)"
      :title="`删除连接「${deleteDialogConn?.name || ''}」`"
      description="删除连接后关联的加密凭据引用将被清除，已有历史流水线引用该连接时可能受影响。"
      confirm-label="确认删除"
      danger
      :loading="busy"
      @close="deleteDialogConn = null"
      @confirm="confirmDeleteConnection"
    />
  </div>
</template>

<style scoped>
.assets-layout {
  display: grid;
  grid-template-columns: 360px minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
}

@media (max-width: 1024px) {
  .assets-layout {
    grid-template-columns: 1fr;
  }
}

.conn-list-pane {
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  padding: var(--space-3);
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.search-box {
  position: relative;
  display: flex;
  align-items: center;
}

.search-ico {
  position: absolute;
  left: 10px;
  color: var(--text-tertiary);
  pointer-events: none;
}

.search-input {
  width: 100%;
  height: 32px;
  padding: 0 10px 0 30px;
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  color: var(--text-primary);
  font-size: var(--text-xs);
}

.search-input:focus {
  outline: none;
  border-color: var(--accent);
}

.conn-items {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 620px;
  overflow-y: auto;
}

.conn-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  background: transparent;
  cursor: pointer;
  text-align: left;
  transition: background-color var(--dur-ui) var(--ease-ui), border-color var(--dur-ui) var(--ease-ui);
}

.conn-item:hover {
  background-color: var(--bg-subtle);
}

.conn-item.is-selected {
  background-color: var(--accent-soft);
  border-color: var(--accent-border);
}

.conn-ico {
  width: 30px;
  height: 30px;
  border-radius: var(--radius-control);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.conn-item.is-selected .conn-ico {
  color: var(--accent);
  border-color: var(--accent-border);
}

.conn-meta {
  flex: 1;
  min-width: 0;
}

.conn-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.conn-name {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.secret-ico {
  color: var(--text-tertiary);
  flex-shrink: 0;
}

.secret-ico.has-secret {
  color: var(--success);
}

.conn-sub {
  margin-top: 2px;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.detail-name {
  font-size: var(--text-lg);
  font-weight: 600;
}

.kv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  gap: var(--space-3);
  padding: 12px;
  border-radius: var(--radius-control);
  background-color: var(--bg-app);
  border: 1px solid var(--border);
}

.kv-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.kv-k {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.kv-v {
  font-size: var(--text-xs);
  color: var(--text-primary);
  word-break: break-all;
}

.assets-table-wrap {
  margin-top: var(--space-4);
}

.assets-hint {
  margin-top: var(--space-3);
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.sub-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.strong-cell {
  font-weight: 500;
  color: var(--text-primary);
}

.masked-cell {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 1px 6px;
  border-radius: 4px;
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  color: var(--text-secondary);
  font-size: var(--text-xs);
}

.type-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.type-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.type-tile {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  cursor: pointer;
  text-align: left;
  transition: border-color var(--dur-ui) var(--ease-ui), background-color var(--dur-ui) var(--ease-ui);
}

.type-tile:hover {
  border-color: var(--border-strong);
}

.type-tile.is-selected {
  border-color: var(--accent);
  background-color: var(--accent-soft);
}

.tile-ico {
  color: var(--text-secondary);
  flex-shrink: 0;
}

.type-tile.is-selected .tile-ico {
  color: var(--accent);
}

.tile-text {
  display: flex;
  flex-direction: column;
}

.tile-name {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.tile-desc {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.selected-type-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  border-radius: var(--radius-control);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
}
</style>
