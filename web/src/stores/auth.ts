import { computed, ref } from "vue";
import { defineStore } from "pinia";
import { api, type ProjectItem, type UserInfo } from "../api/client";

export const DEMO_USERS_META = [
  { username: "maker_alice", label: "Maker Alice", role: "maker", desc: "数据工程师 (设计/冻结/Prepare)" },
  { username: "data_checker_bob", label: "Checker Bob", role: "data_checker", desc: "数据审批人 (Checker 1)" },
  { username: "sec_checker_carol", label: "Checker Carol", role: "security_checker", desc: "安全审批人 (Checker 2 / 策略)" },
  { username: "operator_dave", label: "Operator Dave", role: "operator", desc: "系统操作员 (Commit / 执行 / 回滚)" },
  { username: "auditor_eve", label: "Auditor Eve", role: "auditor", desc: "审计人员 (只读账本与报告)" },
];

export const useAuthStore = defineStore("auth", () => {
  const token = ref<string>(localStorage.getItem("etl_access_token") || "");
  const user = ref<UserInfo | null>(null);
  const projects = ref<ProjectItem[]>([]);
  const activeProjectId = ref<number>(Number(localStorage.getItem("etl_project_id") || "1"));

  const isAuthenticated = computed(() => Boolean(token.value));
  const activeProject = computed(() =>
    projects.value.find((p) => p.id === activeProjectId.value) || projects.value[0] || null
  );
  const activeRoles = computed(() => activeProject.value?.roles || []);

  function setSession(accessToken: string, userInfo: UserInfo, projList: ProjectItem[]) {
    token.value = accessToken;
    user.value = userInfo;
    projects.value = projList;
    localStorage.setItem("etl_access_token", accessToken);
    if (projList.length > 0 && !projList.some((p) => p.id === activeProjectId.value)) {
      activeProjectId.value = projList[0].id;
    }
    localStorage.setItem("etl_project_id", String(activeProjectId.value));
  }

  function selectProject(pid: number) {
    activeProjectId.value = pid;
    localStorage.setItem("etl_project_id", String(pid));
  }

  async function login(username: string, password: string) {
    const res = await api.login(username, password);
    setSession(res.access_token, res.user, res.projects);
  }

  async function hydrate() {
    if (!token.value) return;
    try {
      const res = await api.me();
      user.value = res.user;
      projects.value = res.projects;
      if (res.projects.length > 0 && !res.projects.some((p) => p.id === activeProjectId.value)) {
        selectProject(res.projects[0].id);
      }
    } catch {
      logout();
    }
  }

  function logout() {
    token.value = "";
    user.value = null;
    projects.value = [];
    localStorage.removeItem("etl_access_token");
  }

  return {
    token,
    user,
    projects,
    activeProjectId,
    activeProject,
    activeRoles,
    isAuthenticated,
    login,
    hydrate,
    selectProject,
    logout,
  };
});
