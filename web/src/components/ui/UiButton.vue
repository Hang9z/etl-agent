<script setup lang="ts">
import type { Component } from "vue";
import { Loader2 } from "lucide-vue-next";

defineOptions({ inheritAttrs: false });

withDefaults(
  defineProps<{
    variant?: "primary" | "secondary" | "ghost" | "danger";
    size?: "sm" | "md";
    type?: "button" | "submit" | "reset";
    form?: string;
    loading?: boolean;
    disabled?: boolean;
    disabledReason?: string;
    icon?: Component;
    ariaLabel?: string;
    block?: boolean;
  }>(),
  {
    variant: "secondary",
    size: "md",
    type: "button",
    form: undefined,
    loading: false,
    disabled: false,
    disabledReason: "",
    icon: undefined,
    ariaLabel: undefined,
    block: false,
  }
);
</script>

<template>
  <span
    class="ui-btn-wrap"
    :class="{ 'is-block': block }"
    :title="disabled && disabledReason ? disabledReason : undefined"
  >
    <button
      v-bind="$attrs"
      :type="type"
      :form="form"
      class="ui-btn"
      :class="[`v-${variant}`, `s-${size}`, { 'is-block': block, 'is-loading': loading }]"
      :disabled="disabled || loading"
      :aria-label="ariaLabel"
      :aria-disabled="disabled || loading"
    >
      <Loader2 v-if="loading" :size="size === 'sm' ? 13 : 15" class="spin" />
      <component :is="icon" v-else-if="icon" :size="size === 'sm' ? 13 : 15" />
      <slot />
    </button>
    <span v-if="disabled && disabledReason" class="ui-btn-tooltip" role="tooltip">
      {{ disabledReason }}
    </span>
  </span>
</template>

<style scoped>
.ui-btn-wrap {
  position: relative;
  display: inline-flex;
  vertical-align: middle;
}

.ui-btn-wrap.is-block {
  display: flex;
  width: 100%;
}

.ui-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  user-select: none;
  transition:
    background-color var(--dur-ui) var(--ease-ui),
    border-color var(--dur-ui) var(--ease-ui),
    color var(--dur-ui) var(--ease-ui),
    opacity var(--dur-ui) var(--ease-ui);
}

.ui-btn.is-block {
  width: 100%;
}

.ui-btn.s-sm {
  height: 28px;
  padding: 0 10px;
  font-size: var(--text-xs);
}

.ui-btn.s-md {
  height: 34px;
  padding: 0 14px;
  font-size: var(--text-sm);
}

.ui-btn.v-primary {
  background-color: var(--accent);
  border-color: var(--accent);
  color: var(--accent-fg);
}

.ui-btn.v-primary:hover:not(:disabled) {
  background-color: var(--accent-hover);
  border-color: var(--accent-hover);
}

.ui-btn.v-secondary {
  background-color: var(--bg-subtle);
  border-color: var(--border);
  color: var(--text-primary);
}

.ui-btn.v-secondary:hover:not(:disabled) {
  background-color: var(--bg-elevated);
  border-color: var(--border-strong);
}

.ui-btn.v-ghost {
  background-color: transparent;
  border-color: transparent;
  color: var(--text-secondary);
}

.ui-btn.v-ghost:hover:not(:disabled) {
  background-color: var(--bg-subtle);
  color: var(--text-primary);
}

.ui-btn.v-danger {
  background-color: var(--danger-soft);
  border-color: var(--danger-border);
  color: var(--danger);
}

.ui-btn.v-danger:hover:not(:disabled) {
  background-color: var(--danger);
  border-color: var(--danger);
  color: #ffffff;
}

.ui-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.ui-btn-tooltip {
  position: absolute;
  bottom: calc(100% + 6px);
  left: 50%;
  transform: translateX(-50%) translateY(2px);
  background: var(--bg-elevated);
  color: var(--text-primary);
  border: 1px solid var(--border-strong);
  box-shadow: var(--shadow-overlay);
  padding: 5px 9px;
  border-radius: var(--radius-control);
  font-size: var(--text-2xs);
  white-space: nowrap;
  pointer-events: none;
  opacity: 0;
  z-index: 40;
  transition: opacity var(--dur-ui) var(--ease-ui), transform var(--dur-ui) var(--ease-ui);
}

.ui-btn-wrap:hover .ui-btn-tooltip,
.ui-btn-wrap:focus-within .ui-btn-tooltip {
  opacity: 1;
  transform: translateX(-50%) translateY(0);
}

.spin {
  animation: ui-spin 0.9s linear infinite;
}

@keyframes ui-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
