<script setup lang="ts">
import { useRoute, useRouter } from "vue-router";
import {
  LayoutDashboard,
  Database,
  Workflow,
  ShieldCheck,
  Activity,
  LogOut,
} from "lucide-vue-next";
import { DEMO_USERS_META, useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();

const navItems = [
  { to: "/", label: "总览工作台", icon: LayoutDashboard },
  { to: "/assets", label: "数据源与资产", icon: Database },
  { to: "/studio", label: "Pipeline Studio", icon: Workflow },
  { to: "/operations", label: "审批与运行中心", icon: Activity },
  { to: "/governance", label: "安全治理与 Benchmark", icon: ShieldCheck },
];

async function switchRole(username: string) {
  await auth.login(username, "Demo@123456");
}

function handleLogout() {
  auth.logout();
  router.push("/login");
}
</script>

<template>
  <div class="layout">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-badge">EA</div>
        <div>
          <div style="font-weight: 700; font-size: 14px">ETL-Agent</div>
          <div class="muted">Harness 控制面</div>
        </div>
      </div>

      <nav class="stack" style="gap: 4px; flex: 1">
        <RouterLink
          v-for="item in navItems"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ active: route.path === item.to }"
        >
          <component :is="item.icon" :size="17" />
          <span>{{ item.label }}</span>
        </RouterLink>
      </nav>

      <div class="card" style="padding: 12px; margin-top: 12px">
        <div class="muted" style="margin-bottom: 8px">演示五角色快速切换 (SoD)</div>
        <div class="stack" style="gap: 6px">
          <button
            v-for="u in DEMO_USERS_META"
            :key="u.username"
            class="btn btn-sm"
            :class="{ 'btn-primary': auth.user?.username === u.username }"
            style="justify-content: space-between"
            @click="switchRole(u.username)"
          >
            <span>{{ u.label }}</span>
            <span class="muted" style="font-size: 11px">{{ u.role }}</span>
          </button>
        </div>
      </div>
    </aside>

    <div class="main-area">
      <header class="topbar">
        <div class="row">
          <span class="muted">当前项目</span>
          <select
            class="select"
            style="width: auto; min-width: 220px"
            :value="auth.activeProjectId"
            @change="auth.selectProject(Number(($event.target as HTMLSelectElement).value))"
          >
            <option v-for="p in auth.projects" :key="p.id" :value="p.id">
              {{ p.name }} ({{ p.code }} / {{ p.environment }})
            </option>
          </select>
          <span
            v-if="auth.activeProject"
            class="badge"
            :class="auth.activeProject.environment === 'prod' ? 'badge-danger' : 'badge-ok'"
          >
            {{ auth.activeProject.environment.toUpperCase() }}
          </span>
        </div>

        <div class="row">
          <span class="badge badge-info">{{ auth.user?.display_name || auth.user?.username }}</span>
          <span v-for="r in auth.activeRoles" :key="r" class="badge badge-purple">{{ r }}</span>
          <button class="btn btn-sm" @click="handleLogout">
            <LogOut :size="14" /> 退出
          </button>
        </div>
      </header>

      <main class="content">
        <slot />
      </main>
    </div>
  </div>
</template>
