import { createRouter, createWebHistory } from "vue-router";
import { useAuthStore } from "../stores/auth";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", name: "login", component: () => import("../views/LoginView.vue") },
    { path: "/", name: "overview", component: () => import("../views/OverviewView.vue"), meta: { auth: true } },
    { path: "/assets", name: "assets", component: () => import("../views/AssetsView.vue"), meta: { auth: true } },
    { path: "/studio", name: "studio", component: () => import("../views/StudioView.vue"), meta: { auth: true } },
    { path: "/operations", name: "operations", component: () => import("../views/OperationsView.vue"), meta: { auth: true } },
    { path: "/governance", name: "governance", component: () => import("../views/GovernanceView.vue"), meta: { auth: true } },
  ],
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();
  if (to.meta.auth && !auth.isAuthenticated) {
    return { name: "login" };
  }
  if (auth.isAuthenticated && !auth.user) {
    await auth.hydrate();
  }
  return true;
});

export default router;
