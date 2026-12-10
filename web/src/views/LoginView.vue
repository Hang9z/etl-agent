<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { ApiError } from "../api/client";
import { DEMO_USERS_META, useAuthStore } from "../stores/auth";

const auth = useAuthStore();
const router = useRouter();
const username = ref("maker_alice");
const password = ref("Demo@123456");
const errorMsg = ref("");
const loading = ref(false);

async function doLogin(u = username.value, p = password.value) {
  errorMsg.value = "";
  loading.value = true;
  try {
    await auth.login(u, p);
    await router.push("/");
  } catch (err) {
    errorMsg.value = err instanceof ApiError ? err.detail : String(err);
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div style="min-height: 100vh; display: grid; place-items: center; padding: 24px">
    <div style="width: 100%; max-width: 780px" class="stack">
      <div class="card">
        <div class="row" style="justify-content: space-between; margin-bottom: 16px">
          <div>
            <h1 style="margin: 0; font-size: 22px">ETL-Agent 数据集成控制面</h1>
            <div class="muted">LangGraph 状态机编排 · Agent Harness 安全内核 · SeaTunnel 数据面治理</div>
          </div>
          <span class="badge badge-info">v0.1.0</span>
        </div>

        <div v-if="errorMsg" class="alert alert-danger">{{ errorMsg }}</div>

        <form class="stack" @submit.prevent="doLogin()">
          <div class="grid grid-2">
            <div>
              <label class="muted">用户名</label>
              <input v-model="username" class="input" required />
            </div>
            <div>
              <label class="muted">密码</label>
              <input v-model="password" type="password" class="input" required />
            </div>
          </div>
          <button class="btn btn-primary" :disabled="loading" type="submit">
            {{ loading ? "正在认证..." : "登录控制台" }}
          </button>
        </form>
      </div>

      <div class="card">
        <div class="card-header">
          <h2 class="card-title">五角色演示账号快捷登录（默认密码：Demo@123456）</h2>
        </div>
        <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(220px, 1fr))">
          <button
            v-for="u in DEMO_USERS_META"
            :key="u.username"
            class="card"
            style="text-align: left; cursor: pointer"
            @click="doLogin(u.username, 'Demo@123456')"
          >
            <div class="row" style="justify-content: space-between">
              <strong>{{ u.label }}</strong>
              <span class="badge badge-purple">{{ u.role }}</span>
            </div>
            <div class="muted" style="margin-top: 6px">{{ u.desc }}</div>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
