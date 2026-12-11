<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  Activity,
  CornerDownLeft,
  Database,
  FolderKanban,
  LayoutDashboard,
  Play,
  Search,
  ShieldCheck,
  UserCheck,
  Workflow,
} from "lucide-vue-next";
import { api, type DesignSession, type ExecutionRun, type Preparation } from "../api/client";
import { DEMO_USERS_META, useAuthStore } from "../stores/auth";
import { useToastStore } from "../stores/toast";
import { getRoleMeta, getStatusMeta } from "../utils/labels";

const props = defineProps<{
  open: boolean;
}>();

const emit = defineEmits<{
  close: [];
  roleSwitched: [];
}>();

const auth = useAuthStore();
const toast = useToastStore();
const router = useRouter();

const query = ref("");
const activeIdx = ref(0);
const inputRef = ref<HTMLInputElement | null>(null);
const sessions = ref<DesignSession[]>([]);
const preps = ref<Preparation[]>([]);
const runs = ref<ExecutionRun[]>([]);
const loadingObjects = ref(false);

interface PaletteAction {
  id: string;
  group: string;
  title: string;
  subtitle: string;
  icon: unknown;
  run: () => Promise<unknown> | void;
}

async function fetchQuickObjects() {
  if (!auth.activeProjectId) return;
  loadingObjects.value = true;
  try {
    const pid = auth.activeProjectId;
    const [s, p, r] = await Promise.all([
      api.listSessions(pid).catch(() => []),
      api.listPreparations(pid).catch(() => []),
      api.listRuns(pid).catch(() => []),
    ]);
    sessions.value = s.slice(0, 5);
    preps.value = p.slice(0, 5);
    runs.value = r.slice(0, 5);
  } finally {
    loadingObjects.value = false;
  }
}

watch(
  () => props.open,
  async (val) => {
    if (val) {
      query.value = "";
      activeIdx.value = 0;
      await nextTick();
      inputRef.value?.focus();
      void fetchQuickObjects();
    }
  }
);

const allActions = computed<PaletteAction[]>(() => {
  const list: PaletteAction[] = [
    {
      id: "nav-overview",
      group: "导航页面",
      title: "总览工作台",
      subtitle: "项目 KPI、安全链健康、成员与职责",
      icon: LayoutDashboard,
      run: () => router.push("/"),
    },
    {
      id: "nav-assets",
      group: "导航页面",
      title: "数据源与资产",
      subtitle: "连接管理、只读脱敏探查、凭据轮转",
      icon: Database,
      run: () => router.push("/assets"),
    },
    {
      id: "nav-studio",
      group: "导航页面",
      title: "Pipeline Studio",
      subtitle: "自然语言编排、8 项门禁、试运行与版本冻结",
      icon: Workflow,
      run: () => router.push("/studio"),
    },
    {
      id: "nav-ops",
      group: "导航页面",
      title: "审批与运行中心",
      subtitle: "四眼审批队列、Commit 签发、监控诊断与受管回滚",
      icon: Activity,
      run: () => router.push("/operations"),
    },
    {
      id: "nav-gov",
      group: "导航页面",
      title: "治理与审计",
      subtitle: "L0/L1/L2 Benchmark、安全策略进化、Evidence Ledger",
      icon: ShieldCheck,
      run: () => router.push("/governance"),
    },
  ];

  for (const s of sessions.value) {
    list.push({
      id: `sess-${s.id}`,
      group: "最近设计会话",
      title: `Session #${s.id} · ${s.user_prompt.slice(0, 32)}`,
      subtitle: `${getStatusMeta(s.status).label} (${s.status})`,
      icon: Workflow,
      run: () => router.push({ path: "/studio", query: { session: String(s.id) } }),
    });
  }

  for (const p of preps.value) {
    list.push({
      id: `prep-${p.id}`,
      group: "最近准备单",
      title: `准备单 #${p.id} · Pipeline #${p.pipeline_id}`,
      subtitle: `${p.risk_level} · ${getStatusMeta(p.status).label}`,
      icon: ShieldCheck,
      run: () =>
        router.push({ path: "/operations", query: { tab: "approvals", prep: String(p.id) } }),
    });
  }

  for (const r of runs.value) {
    list.push({
      id: `run-${r.id}`,
      group: "最近执行记录",
      title: `Run #${r.id} · Preparation #${r.preparation_id}`,
      subtitle: `${getStatusMeta(r.status).label} · ${r.capability_jti.slice(0, 12)}…`,
      icon: Play,
      run: () => router.push({ path: "/operations", query: { tab: "runs", run: String(r.id) } }),
    });
  }

  for (const proj of auth.projects) {
    list.push({
      id: `proj-${proj.id}`,
      group: "切换项目",
      title: `${proj.name} (${proj.code})`,
      subtitle: `环境: ${proj.environment.toUpperCase()}`,
      icon: FolderKanban,
      run: () => {
        auth.selectProject(proj.id);
        toast.info(`已切换项目为 ${proj.name}`);
      },
    });
  }

  for (const u of DEMO_USERS_META) {
    const roleInfo = getRoleMeta(u.role);
    list.push({
      id: `role-${u.username}`,
      group: "切换演示角色",
      title: `${u.label} (${roleInfo.label})`,
      subtitle: `${u.role} · ${u.desc}`,
      icon: UserCheck,
      run: async () => {
        await auth.login(u.username, "Demo@123456");
        toast.success(`已切换演示角色为 ${u.label}`);
        emit("roleSwitched");
      },
    });
  }

  return list;
});

const filteredActions = computed(() => {
  const q = query.value.trim().toLowerCase();
  if (!q) return allActions.value;
  return allActions.value.filter(
    (a) =>
      a.title.toLowerCase().includes(q) ||
      a.subtitle.toLowerCase().includes(q) ||
      a.group.toLowerCase().includes(q)
  );
});

watch(filteredActions, () => {
  activeIdx.value = 0;
});

async function executeAction(action: PaletteAction) {
  emit("close");
  await action.run();
}

function handleKeydown(e: KeyboardEvent) {
  if (!props.open) return;
  if (e.key === "Escape") {
    e.preventDefault();
    emit("close");
    return;
  }
  if (e.key === "ArrowDown") {
    e.preventDefault();
    if (filteredActions.value.length > 0) {
      activeIdx.value = (activeIdx.value + 1) % filteredActions.value.length;
    }
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    if (filteredActions.value.length > 0) {
      activeIdx.value =
        (activeIdx.value - 1 + filteredActions.value.length) % filteredActions.value.length;
    }
  } else if (e.key === "Enter") {
    const target = filteredActions.value[activeIdx.value];
    if (target) {
      e.preventDefault();
      void executeAction(target);
    }
  }
}

window.addEventListener("keydown", handleKeydown);
onBeforeUnmount(() => {
  window.removeEventListener("keydown", handleKeydown);
});
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="palette-backdrop" @click.self="emit('close')">
      <div class="palette" role="dialog" aria-modal="true" aria-label="快速命令面板">
        <div class="palette-search">
          <Search :size="16" class="search-icon" />
          <input
            ref="inputRef"
            v-model="query"
            class="palette-input"
            placeholder="搜索页面、项目、演示角色、Session / Prepare / Run…"
          />
          <kbd class="kbd">ESC</kbd>
        </div>

        <div class="palette-list">
          <div v-if="filteredActions.length === 0" class="palette-empty">
            没有匹配的命令或对象
          </div>
          <button
            v-for="(item, idx) in filteredActions"
            :key="item.id"
            type="button"
            class="palette-item"
            :class="{ 'is-active': idx === activeIdx }"
            @mouseenter="activeIdx = idx"
            @click="executeAction(item)"
          >
            <component :is="item.icon" :size="15" class="item-icon" />
            <div class="item-text">
              <span class="item-title">{{ item.title }}</span>
              <span class="item-sub">{{ item.subtitle }}</span>
            </div>
            <span class="item-group">{{ item.group }}</span>
            <CornerDownLeft v-if="idx === activeIdx" :size="13" class="item-enter" />
          </button>
        </div>

        <div class="palette-footer">
          <span>↑↓ 选择</span>
          <span>Enter 执行</span>
          <span v-if="loadingObjects">正在同步最近对象…</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.palette-backdrop {
  position: fixed;
  inset: 0;
  z-index: 80;
  background-color: var(--bg-overlay);
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding-top: 10vh;
}

.palette {
  width: 620px;
  max-width: 92vw;
  background-color: var(--bg-surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-overlay);
  overflow: hidden;
}

.palette-search {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border);
}

.search-icon {
  color: var(--text-tertiary);
  flex-shrink: 0;
}

.palette-input {
  flex: 1;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-md);
  outline: none;
}

.palette-input::placeholder {
  color: var(--text-tertiary);
}

.kbd {
  padding: 2px 6px;
  border-radius: 4px;
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  color: var(--text-tertiary);
  font-family: var(--font-mono);
  font-size: 10px;
}

.palette-list {
  max-height: 360px;
  overflow-y: auto;
  padding: 6px;
}

.palette-empty {
  padding: 28px 16px;
  text-align: center;
  color: var(--text-tertiary);
  font-size: var(--text-xs);
}

.palette-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: none;
  background: transparent;
  border-radius: var(--radius-control);
  cursor: pointer;
  text-align: left;
  color: var(--text-primary);
}

.palette-item.is-active {
  background-color: var(--accent-soft);
}

.item-icon {
  color: var(--text-secondary);
  flex-shrink: 0;
}

.palette-item.is-active .item-icon {
  color: var(--accent);
}

.item-text {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.item-title {
  font-size: var(--text-sm);
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-sub {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.item-group {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
  padding: 2px 6px;
  border-radius: 4px;
  background-color: var(--bg-subtle);
  flex-shrink: 0;
}

.item-enter {
  color: var(--accent);
  flex-shrink: 0;
}

.palette-footer {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 8px 14px;
  border-top: 1px solid var(--border);
  background-color: var(--bg-subtle);
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}
</style>
