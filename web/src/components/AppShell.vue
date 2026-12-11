<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  Activity,
  Check,
  ChevronDown,
  Command,
  Database,
  LayoutDashboard,
  LogOut,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Shield,
  ShieldCheck,
  Sun,
  UserCheck,
  Workflow,
} from "lucide-vue-next";
import { api } from "../api/client";
import { DEMO_USERS_META, useAuthStore } from "../stores/auth";
import { useThemeStore } from "../stores/theme";
import { useToastStore } from "../stores/toast";
import { getRoleMeta } from "../utils/labels";
import CommandPalette from "./CommandPalette.vue";
import UiBadge from "./ui/UiBadge.vue";

const auth = useAuthStore();
const themeStore = useThemeStore();
const toast = useToastStore();
const route = useRoute();
const router = useRouter();

const SIDEBAR_KEY = "etl_sidebar_collapsed";
const userCollapsed = ref<boolean>(localStorage.getItem(SIDEBAR_KEY) === "1");
const viewportNarrow = ref<boolean>(typeof window !== "undefined" ? window.innerWidth < 1024 : false);
const sidebarCollapsed = computed(() => viewportNarrow.value || userCollapsed.value);

const pendingApprovals = ref<number>(0);
const paletteOpen = ref(false);
const userMenuOpen = ref(false);
const roleSubmenuOpen = ref(false);
const userMenuRef = ref<HTMLElement | null>(null);

const navItems = computed(() => [
  { to: "/", label: "总览", icon: LayoutDashboard, count: 0 },
  { to: "/assets", label: "数据源", icon: Database, count: 0 },
  { to: "/studio", label: "Pipeline Studio", icon: Workflow, count: 0 },
  { to: "/operations", label: "审批与运行", icon: Activity, count: pendingApprovals.value },
  { to: "/governance", label: "治理与审计", icon: ShieldCheck, count: 0 },
]);

const currentNavLabel = computed(() => {
  return navItems.value.find((item) => item.to === route.path)?.label || "控制室";
});

const envTone = computed(() => {
  const env = auth.activeProject?.environment;
  if (env === "prod") return "danger";
  if (env === "staging") return "warning";
  return "neutral";
});

const primaryRole = computed(() => auth.activeRoles[0] || "auditor");

const userInitial = computed(() => {
  const name = auth.user?.display_name || auth.user?.username || "U";
  return name.slice(0, 1).toUpperCase();
});

function toggleSidebar() {
  userCollapsed.value = !userCollapsed.value;
  localStorage.setItem(SIDEBAR_KEY, userCollapsed.value ? "1" : "0");
}

async function refreshPendingCount() {
  if (!auth.activeProjectId || !auth.isAuthenticated) return;
  try {
    const preps = await api.listPreparations(auth.activeProjectId);
    pendingApprovals.value = preps.filter((p) => p.status === "pending_approval").length;
  } catch {
    // ignore transient preparation count errors in shell badge
  }
}

async function switchRole(username: string) {
  try {
    await auth.login(username, "Demo@123456");
    userMenuOpen.value = false;
    roleSubmenuOpen.value = false;
    const meta = DEMO_USERS_META.find((u) => u.username === username);
    toast.success(`已切换演示角色：${meta?.label || username}`);
    await refreshPendingCount();
  } catch (err) {
    toast.error(err, "切换角色失败");
  }
}

function handleLogout() {
  userMenuOpen.value = false;
  auth.logout();
  router.push("/login");
}

function onGlobalKeydown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    paletteOpen.value = !paletteOpen.value;
  }
}

function onDocumentClick(e: MouseEvent) {
  if (userMenuOpen.value && userMenuRef.value && !userMenuRef.value.contains(e.target as Node)) {
    userMenuOpen.value = false;
    roleSubmenuOpen.value = false;
  }
}

function onResize() {
  viewportNarrow.value = window.innerWidth < 1024;
}

onMounted(() => {
  void refreshPendingCount();
  window.addEventListener("keydown", onGlobalKeydown);
  window.addEventListener("click", onDocumentClick);
  window.addEventListener("resize", onResize);
});

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onGlobalKeydown);
  window.removeEventListener("click", onDocumentClick);
  window.removeEventListener("resize", onResize);
});

watch(() => [auth.activeProjectId, route.path, auth.user?.username], () => {
  void refreshPendingCount();
});
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar" :class="{ 'is-collapsed': sidebarCollapsed }">
      <div class="brand-row">
        <RouterLink to="/" class="brand">
          <div class="brand-mark">
            <Shield :size="16" />
          </div>
          <div v-if="!sidebarCollapsed" class="brand-text">
            <div class="brand-name">ETL-Agent</div>
            <div class="brand-sub">Harness Control Plane</div>
          </div>
        </RouterLink>
        <button
          v-if="!viewportNarrow"
          type="button"
          class="rail-toggle"
          :aria-label="sidebarCollapsed ? '展开侧栏' : '折叠侧栏'"
          :title="sidebarCollapsed ? '展开导航栏' : '折叠导航栏'"
          @click="toggleSidebar"
        >
          <PanelLeftOpen v-if="sidebarCollapsed" :size="15" />
          <PanelLeftClose v-else :size="15" />
        </button>
      </div>

      <nav class="nav-list" aria-label="主导航">
        <RouterLink
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ 'is-active': route.path === item.to }"
          :title="sidebarCollapsed ? item.label : undefined"
        >
          <component :is="item.icon" :size="17" class="nav-icon" />
          <span v-if="!sidebarCollapsed" class="nav-label">{{ item.label }}</span>
          <span
            v-if="item.count > 0"
            class="nav-count tabular"
            :class="{ 'is-dot-only': sidebarCollapsed }"
          >
            {{ sidebarCollapsed ? "" : item.count }}
          </span>
        </RouterLink>
      </nav>

      <div class="sidebar-foot">
        <div v-if="!sidebarCollapsed" class="chain-hint">
          <span class="chain-dot" />
          <span>Zero-Plaintext · Four-Eyes</span>
        </div>
      </div>
    </aside>

    <div class="main-wrap">
      <header class="topbar">
        <div class="topbar-left">
          <div class="project-picker">
            <select
              class="project-select"
              aria-label="选择当前项目"
              :value="auth.activeProjectId"
              @change="auth.selectProject(Number(($event.target as HTMLSelectElement).value))"
            >
              <option v-for="p in auth.projects" :key="p.id" :value="p.id">
                {{ p.name }} ({{ p.code }})
              </option>
            </select>
            <UiBadge v-if="auth.activeProject" :tone="envTone">
              {{ auth.activeProject.environment.toUpperCase() }}
            </UiBadge>
          </div>
        </div>

        <div class="topbar-center" aria-label="面包屑导航">
          <span class="crumb-root mono">{{ auth.activeProject?.code || "control-plane" }}</span>
          <span class="crumb-sep">/</span>
          <span class="crumb-current">{{ currentNavLabel }}</span>
        </div>

        <div class="topbar-right">
          <button
            type="button"
            class="cmd-trigger"
            aria-label="打开命令面板"
            @click="paletteOpen = true"
          >
            <Command :size="13" />
            <span class="cmd-text">命令面板</span>
            <kbd class="cmd-kbd">⌘K</kbd>
          </button>

          <button
            type="button"
            class="icon-btn"
            :aria-label="themeStore.theme === 'dark' ? '切换浅色主题' : '切换深色主题'"
            :title="themeStore.theme === 'dark' ? '切换浅色主题' : '切换深色主题'"
            @click="themeStore.toggleTheme()"
          >
            <Sun v-if="themeStore.theme === 'dark'" :size="16" />
            <Moon v-else :size="16" />
          </button>

          <UiBadge tone="accent" :title="`当前项目权限：${auth.activeRoles.join(', ')}`">
            {{ getRoleMeta(primaryRole).label }}
          </UiBadge>

          <div ref="userMenuRef" class="user-menu-wrap">
            <button
              type="button"
              class="user-trigger"
              :aria-expanded="userMenuOpen"
              aria-label="用户与演示角色菜单"
              @click="userMenuOpen = !userMenuOpen"
            >
              <span class="avatar">{{ userInitial }}</span>
              <span class="user-name">{{ auth.user?.username || "未登录" }}</span>
              <ChevronDown :size="14" class="caret" />
            </button>

            <div v-if="userMenuOpen" class="user-dropdown" role="menu">
              <div class="menu-profile">
                <div class="profile-name">{{ auth.user?.display_name || auth.user?.username }}</div>
                <div class="profile-roles mono">{{ auth.activeRoles.join(" · ") || "无项目角色" }}</div>
              </div>

              <div class="menu-divider" />

              <button
                type="button"
                class="menu-item"
                @click="roleSubmenuOpen = !roleSubmenuOpen"
              >
                <UserCheck :size="14" />
                <span class="flex-1">切换演示角色</span>
                <ChevronDown :size="13" :class="{ rotated: roleSubmenuOpen }" />
              </button>

              <div v-if="roleSubmenuOpen" class="role-submenu">
                <button
                  v-for="u in DEMO_USERS_META"
                  :key="u.username"
                  type="button"
                  class="role-option"
                  :class="{ 'is-current': auth.user?.username === u.username }"
                  @click="switchRole(u.username)"
                >
                  <div class="role-option-main">
                    <span class="role-option-name">{{ u.label }}</span>
                    <span class="role-option-desc">{{ getRoleMeta(u.role).label }}</span>
                  </div>
                  <Check v-if="auth.user?.username === u.username" :size="13" class="check-icon" />
                </button>
              </div>

              <div class="menu-divider" />

              <button type="button" class="menu-item is-danger" @click="handleLogout">
                <LogOut :size="14" />
                <span>退出登录</span>
              </button>
            </div>
          </div>
        </div>
      </header>

      <main class="content-area">
        <div class="content-inner">
          <slot />
        </div>
      </main>
    </div>

    <CommandPalette
      :open="paletteOpen"
      @close="paletteOpen = false"
      @role-switched="refreshPendingCount"
    />
  </div>
</template>

<style scoped>
.app-shell {
  display: flex;
  min-height: 100vh;
  background-color: var(--bg-app);
}

.sidebar {
  width: 232px;
  flex-shrink: 0;
  background-color: var(--bg-surface);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 12px 10px;
  transition: width var(--dur-ui) var(--ease-ui);
}

.sidebar.is-collapsed {
  width: 64px;
  padding: 12px 8px;
}

.brand-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 2px 4px 14px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 12px;
}

.sidebar.is-collapsed .brand-row {
  flex-direction: column;
  gap: 8px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.brand-mark {
  width: 30px;
  height: 30px;
  border-radius: var(--radius-control);
  background-color: var(--accent-soft);
  border: 1px solid var(--accent-border);
  color: var(--accent);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.brand-text {
  min-width: 0;
}

.brand-name {
  font-size: var(--text-md);
  font-weight: 600;
  color: var(--text-primary);
  line-height: 1.2;
}

.brand-sub {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
  white-space: nowrap;
}

.rail-toggle {
  width: 26px;
  height: 26px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-tertiary);
  display: grid;
  place-items: center;
  cursor: pointer;
  flex-shrink: 0;
}

.rail-toggle:hover {
  background-color: var(--bg-subtle);
  color: var(--text-primary);
}

.nav-list {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.nav-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 36px;
  padding: 0 10px;
  border-radius: var(--radius-control);
  color: var(--text-secondary);
  font-size: var(--text-sm);
  font-weight: 500;
  transition: background-color var(--dur-ui) var(--ease-ui), color var(--dur-ui) var(--ease-ui);
}

.sidebar.is-collapsed .nav-item {
  justify-content: center;
  padding: 0;
}

.nav-item:hover {
  background-color: var(--bg-subtle);
  color: var(--text-primary);
}

.nav-item.is-active {
  background-color: var(--accent-soft);
  color: var(--accent);
}

.nav-icon {
  flex-shrink: 0;
}

.nav-label {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-count {
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: var(--radius-pill);
  background-color: var(--warning-soft);
  border: 1px solid var(--warning-border);
  color: var(--warning);
  font-size: var(--text-2xs);
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.nav-count.is-dot-only {
  position: absolute;
  top: 6px;
  right: 10px;
  min-width: 7px;
  width: 7px;
  height: 7px;
  padding: 0;
  background-color: var(--warning);
  border: none;
}

.sidebar-foot {
  padding-top: 12px;
  border-top: 1px solid var(--border);
}

.chain-hint {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 4px 8px;
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.chain-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background-color: var(--success);
}

.main-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 30;
  height: 52px;
  padding: 0 var(--space-5);
  background-color: var(--bg-surface);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
}

.topbar-left,
.topbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.project-picker {
  display: flex;
  align-items: center;
  gap: 8px;
}

.project-select {
  height: 30px;
  padding: 0 8px;
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  color: var(--text-primary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
  max-width: 240px;
}

.project-select:focus {
  outline: none;
  border-color: var(--accent);
}

.topbar-center {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.crumb-root {
  color: var(--text-tertiary);
}

.crumb-sep {
  color: var(--text-tertiary);
}

.crumb-current {
  font-weight: 500;
  color: var(--text-primary);
}

@media (max-width: 960px) {
  .topbar-center,
  .cmd-text {
    display: none;
  }
}

.cmd-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 9px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: border-color var(--dur-ui) var(--ease-ui), color var(--dur-ui) var(--ease-ui);
}

.cmd-trigger:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.cmd-kbd {
  font-family: var(--font-mono);
  font-size: 10px;
  padding: 1px 4px;
  border-radius: 3px;
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  color: var(--text-tertiary);
}

.icon-btn {
  width: 30px;
  height: 30px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.icon-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.user-menu-wrap {
  position: relative;
}

.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  height: 30px;
  padding: 0 8px 0 4px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  color: var(--text-primary);
  font-size: var(--text-xs);
  cursor: pointer;
}

.user-trigger:hover {
  border-color: var(--border-strong);
}

.avatar {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background-color: var(--accent-soft);
  border: 1px solid var(--accent-border);
  color: var(--accent);
  font-size: var(--text-2xs);
  font-weight: 600;
  display: grid;
  place-items: center;
}

.user-name {
  font-family: var(--font-mono);
  font-size: var(--text-xs);
}

.caret {
  color: var(--text-tertiary);
}

.user-dropdown {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  width: 260px;
  background-color: var(--bg-surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-overlay);
  padding: 6px;
  z-index: 50;
}

.menu-profile {
  padding: 8px 10px;
}

.profile-name {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.profile-roles {
  margin-top: 2px;
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.menu-divider {
  height: 1px;
  background-color: var(--border);
  margin: 4px 0;
}

.menu-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border: none;
  background: transparent;
  border-radius: var(--radius-control);
  color: var(--text-primary);
  font-size: var(--text-xs);
  cursor: pointer;
  text-align: left;
}

.menu-item:hover {
  background-color: var(--bg-subtle);
}

.menu-item.is-danger {
  color: var(--danger);
}

.flex-1 {
  flex: 1;
}

.rotated {
  transform: rotate(180deg);
}

.role-submenu {
  margin: 2px 0 4px 10px;
  padding-left: 8px;
  border-left: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.role-option {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border: none;
  background: transparent;
  border-radius: var(--radius-control);
  cursor: pointer;
  text-align: left;
}

.role-option:hover {
  background-color: var(--bg-subtle);
}

.role-option.is-current {
  background-color: var(--accent-soft);
}

.role-option-main {
  display: flex;
  flex-direction: column;
}

.role-option-name {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-primary);
}

.role-option-desc {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.check-icon {
  color: var(--accent);
}

.content-area {
  flex: 1;
  padding: var(--space-5) var(--space-6) var(--space-8);
}

.content-inner {
  max-width: 1440px;
  margin: 0 auto;
}
</style>
