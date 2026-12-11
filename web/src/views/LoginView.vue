<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { ArrowRight, Moon, Shield, Sun } from "lucide-vue-next";
import { ApiError } from "../api/client";
import { DEMO_USERS_META, useAuthStore } from "../stores/auth";
import { useThemeStore } from "../stores/theme";
import { getRoleMeta } from "../utils/labels";
import UiBadge from "../components/ui/UiBadge.vue";
import UiButton from "../components/ui/UiButton.vue";
import UiField from "../components/ui/UiField.vue";
import UiInput from "../components/ui/UiInput.vue";

const auth = useAuthStore();
const themeStore = useThemeStore();
const router = useRouter();

const username = ref("maker_alice");
const password = ref("Demo@123456");
const errorMsg = ref("");
const loading = ref(false);

const chainNodes = [
  { code: "01", title: "脱敏探查", desc: "L1-L4 敏感识别 · 采样掩码" },
  { code: "02", title: "LangGraph 编排", desc: "受控澄清 · Checkpoint 恢复" },
  { code: "03", title: "8 项静态门禁", desc: "零明文 · 只读 SQL · 影子表隔离" },
  { code: "04", title: "SHA256 冻结", desc: "不可变版本 · Prepare 准备单" },
  { code: "05", title: "四眼双审", desc: "Data + Security Checker SoD" },
  { code: "06", title: "Ed25519 Commit", desc: "单次 Capability · 原子 Swap 发布" },
];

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
  <div class="login-page">
    <button
      type="button"
      class="theme-btn"
      :aria-label="themeStore.theme === 'dark' ? '切换浅色主题' : '切换深色主题'"
      @click="themeStore.toggleTheme()"
    >
      <Sun v-if="themeStore.theme === 'dark'" :size="15" />
      <Moon v-else :size="15" />
    </button>

    <section class="brand-pane">
      <div class="brand-header">
        <div class="brand-logo">
          <Shield :size="18" />
        </div>
        <div>
          <div class="brand-name">ETL-Agent</div>
          <div class="brand-tag">Harness Control Plane · v0.1.0</div>
        </div>
      </div>

      <div class="brand-hero">
        <h1 class="hero-title">让 AI 生成 ETL，<br />让规则守住生产</h1>
        <p class="hero-desc">
          从零明文数据探查、确定性静态门禁、不可变版本冻结，到四眼职责分离审批、一次性 Ed25519 Capability 签发与防篡改证据账本，全链路可验证、可阻断、可回滚。
        </p>
      </div>

      <div class="chain-diagram" aria-label="安全治理链示意">
        <svg class="chain-svg" viewBox="0 0 560 40" preserveAspectRatio="none" aria-hidden="true">
          <line x1="20" y1="20" x2="540" y2="20" class="svg-base-line" />
          <line x1="20" y1="20" x2="540" y2="20" class="svg-flow-line" />
          <circle
            v-for="i in 6"
            :key="i"
            :cx="20 + (i - 1) * 104"
            cy="20"
            r="4.5"
            class="svg-node"
          />
        </svg>
        <div class="chain-grid">
          <div v-for="node in chainNodes" :key="node.code" class="chain-node">
            <span class="node-code mono">{{ node.code }}</span>
            <div class="node-title">{{ node.title }}</div>
            <div class="node-desc">{{ node.desc }}</div>
          </div>
        </div>
      </div>
    </section>

    <section class="auth-pane">
      <div class="auth-card">
        <div class="auth-head">
          <h2>登录控制室</h2>
          <p class="muted">输入账号凭据或使用下方五角色演示账号快速进入</p>
        </div>

        <div v-if="errorMsg" class="login-error" role="alert">
          {{ errorMsg }}
        </div>

        <form class="stack" @submit.prevent="doLogin()">
          <UiField label="用户名" required>
            <UiInput v-model="username" placeholder="例如 maker_alice" required />
          </UiField>
          <UiField label="密码" required>
            <UiInput v-model="password" type="password" placeholder="输入密码" required />
          </UiField>
          <UiButton type="submit" variant="primary" :loading="loading" block>
            {{ loading ? "正在认证…" : "登录控制台" }}
          </UiButton>
        </form>

        <div class="demo-section">
          <div class="demo-header">
            <span>演示账号快速登录</span>
            <span class="mono tertiary">默认密码 Demo@123456</span>
          </div>

          <div class="demo-list">
            <button
              v-for="u in DEMO_USERS_META"
              :key="u.username"
              type="button"
              class="demo-row"
              :disabled="loading"
              @click="doLogin(u.username, 'Demo@123456')"
            >
              <span class="demo-avatar">{{ u.label.slice(0, 1) }}</span>
              <span class="demo-main">
                <span class="demo-top">
                  <span class="demo-name">{{ u.label }}</span>
                  <UiBadge tone="neutral">{{ getRoleMeta(u.role).label }}</UiBadge>
                </span>
                <span class="demo-desc">{{ getRoleMeta(u.role).desc }}</span>
              </span>
              <ArrowRight :size="14" class="demo-arrow" />
            </button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.login-page {
  position: relative;
  min-height: 100vh;
  display: grid;
  grid-template-columns: 55% 45%;
  background-color: var(--bg-app);
}

.theme-btn {
  position: fixed;
  top: 16px;
  right: 16px;
  z-index: 20;
  width: 32px;
  height: 32px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-surface);
  color: var(--text-secondary);
  display: grid;
  place-items: center;
  cursor: pointer;
}

.theme-btn:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.brand-pane {
  padding: 48px 56px;
  border-right: 1px solid var(--border);
  background-color: var(--bg-surface);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 32px;
}

.brand-header {
  display: flex;
  align-items: center;
  gap: 12px;
}

.brand-logo {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-control);
  background-color: var(--accent-soft);
  border: 1px solid var(--accent-border);
  color: var(--accent);
  display: grid;
  place-items: center;
}

.brand-name {
  font-size: var(--text-lg);
  font-weight: 600;
  color: var(--text-primary);
}

.brand-tag {
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.brand-hero {
  max-width: 560px;
}

.hero-title {
  font-size: 32px;
  font-weight: 600;
  line-height: 1.25;
  letter-spacing: -0.02em;
  color: var(--text-primary);
}

.hero-desc {
  margin-top: 16px;
  font-size: var(--text-md);
  line-height: 1.65;
  color: var(--text-secondary);
}

.chain-diagram {
  padding: 20px;
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  background-color: var(--bg-app);
}

.chain-svg {
  width: 100%;
  height: 32px;
  display: block;
}

.svg-base-line {
  stroke: var(--border-strong);
  stroke-width: 1.5;
}

.svg-flow-line {
  stroke: var(--accent);
  stroke-width: 1.5;
  stroke-dasharray: 6 10;
  opacity: 0.65;
  animation: chain-flow 12s linear infinite;
}

.svg-node {
  fill: var(--bg-surface);
  stroke: var(--accent);
  stroke-width: 1.5;
}

@keyframes chain-flow {
  to {
    stroke-dashoffset: -160;
  }
}

.chain-grid {
  margin-top: 8px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.chain-node {
  padding: 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-surface);
}

.node-code {
  font-size: var(--text-2xs);
  color: var(--accent);
}

.node-title {
  margin-top: 2px;
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.node-desc {
  margin-top: 2px;
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.auth-pane {
  display: grid;
  place-items: center;
  padding: 36px 32px;
}

.auth-card {
  width: 100%;
  max-width: 440px;
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-card);
  padding: 24px;
}

.auth-head {
  margin-bottom: 18px;
}

.auth-head h2 {
  font-size: var(--text-xl);
  font-weight: 600;
}

.auth-head p {
  margin-top: 4px;
}

.login-error {
  margin-bottom: 14px;
  padding: 10px 12px;
  border-radius: var(--radius-control);
  background-color: var(--danger-soft);
  border: 1px solid var(--danger-border);
  color: var(--danger);
  font-size: var(--text-xs);
}

.demo-section {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
}

.demo-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-secondary);
}

.demo-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.demo-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  cursor: pointer;
  text-align: left;
  transition: border-color var(--dur-ui) var(--ease-ui), background-color var(--dur-ui) var(--ease-ui);
}

.demo-row:hover:not(:disabled) {
  border-color: var(--accent-border);
  background-color: var(--bg-elevated);
}

.demo-row:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.demo-avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background-color: var(--bg-surface);
  border: 1px solid var(--border-strong);
  color: var(--text-primary);
  font-size: var(--text-xs);
  font-weight: 600;
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.demo-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.demo-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.demo-name {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-primary);
}

.demo-desc {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.demo-arrow {
  color: var(--text-tertiary);
  flex-shrink: 0;
}

@media (max-width: 960px) {
  .login-page {
    grid-template-columns: 1fr;
  }
  .brand-pane {
    padding: 28px 24px;
    border-right: none;
    border-bottom: 1px solid var(--border);
  }
  .chain-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
