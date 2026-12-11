<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  ShieldAlert,
  X,
  XCircle,
} from "lucide-vue-next";
import { useToastStore } from "../../stores/toast";

const toast = useToastStore();
</script>

<template>
  <Teleport to="body">
    <div class="ui-toast-stack" aria-live="polite" aria-atomic="true">
      <TransitionGroup name="toast-slide">
        <div
          v-for="item in toast.items"
          :key="item.id"
          class="ui-toast"
          :class="`tone-${item.tone}`"
          role="status"
        >
          <div class="toast-icon">
            <ShieldAlert v-if="item.tone === 'blocked'" :size="17" />
            <CheckCircle2 v-else-if="item.tone === 'success'" :size="17" />
            <AlertTriangle v-else-if="item.tone === 'warning'" :size="17" />
            <XCircle v-else-if="item.tone === 'danger'" :size="17" />
            <Info v-else :size="17" />
          </div>
          <div class="toast-body">
            <div class="toast-title">{{ item.title }}</div>
            <div v-if="item.detail" class="toast-detail">{{ item.detail }}</div>
          </div>
          <button
            type="button"
            class="toast-close"
            aria-label="关闭通知"
            @click="toast.dismiss(item.id)"
          >
            <X :size="14" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.ui-toast-stack {
  position: fixed;
  bottom: 16px;
  right: 16px;
  z-index: 90;
  display: flex;
  flex-direction: column-reverse;
  gap: var(--space-2);
  width: 380px;
  max-width: calc(100vw - 32px);
  pointer-events: none;
}

.ui-toast {
  pointer-events: auto;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 12px;
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-overlay);
}

.ui-toast.tone-success {
  border-left: 3px solid var(--success);
}

.ui-toast.tone-success .toast-icon {
  color: var(--success);
}

.ui-toast.tone-info .toast-icon {
  color: var(--info);
}

.ui-toast.tone-warning {
  border-left: 3px solid var(--warning);
}

.ui-toast.tone-warning .toast-icon {
  color: var(--warning);
}

.ui-toast.tone-danger {
  border-left: 3px solid var(--danger);
}

.ui-toast.tone-danger .toast-icon {
  color: var(--danger);
}

.ui-toast.tone-blocked {
  background-color: var(--bg-surface);
  border-color: var(--danger-border);
  border-left: 3px solid var(--danger);
}

.ui-toast.tone-blocked .toast-icon {
  color: var(--danger);
}

.ui-toast.tone-blocked .toast-title {
  color: var(--danger);
}

.toast-icon {
  padding-top: 1px;
  flex-shrink: 0;
}

.toast-body {
  flex: 1;
  min-width: 0;
}

.toast-title {
  font-size: var(--text-sm);
  font-weight: 600;
  color: var(--text-primary);
}

.toast-detail {
  margin-top: 2px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
  word-break: break-word;
}

.toast-close {
  border: none;
  background: transparent;
  color: var(--text-tertiary);
  cursor: pointer;
  padding: 2px;
  border-radius: 4px;
}

.toast-close:hover {
  color: var(--text-primary);
  background: var(--bg-subtle);
}

.toast-slide-enter-active,
.toast-slide-leave-active {
  transition: opacity var(--dur-ui) var(--ease-ui), transform var(--dur-ui) var(--ease-ui);
}

.toast-slide-enter-from,
.toast-slide-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}
</style>
