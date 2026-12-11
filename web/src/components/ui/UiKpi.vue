<script setup lang="ts">
import type { Component } from "vue";
import type { SemanticTone } from "../../utils/labels";

withDefaults(
  defineProps<{
    label: string;
    value: string | number;
    subtext?: string;
    trend?: string;
    tone?: SemanticTone;
    icon?: Component;
    clickable?: boolean;
  }>(),
  {
    subtext: "",
    trend: "",
    tone: "neutral",
    icon: undefined,
    clickable: false,
  }
);
</script>

<template>
  <component
    :is="clickable ? 'button' : 'div'"
    :type="clickable ? 'button' : undefined"
    class="ui-kpi"
    :class="[`tone-${tone}`, { 'is-clickable': clickable }]"
  >
    <div class="kpi-top">
      <span class="kpi-label">{{ label }}</span>
      <component :is="icon" v-if="icon" :size="15" class="kpi-icon" />
    </div>
    <div class="kpi-main">
      <span class="kpi-value tabular">{{ value }}</span>
      <span v-if="trend" class="kpi-trend tabular">{{ trend }}</span>
    </div>
    <div v-if="subtext || $slots.default" class="kpi-sub">
      <slot>{{ subtext }}</slot>
    </div>
  </component>
</template>

<style scoped>
.ui-kpi {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-4) var(--space-5);
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-card);
  text-align: left;
  width: 100%;
  transition: border-color var(--dur-ui) var(--ease-ui), background-color var(--dur-ui) var(--ease-ui);
}

.ui-kpi.is-clickable {
  cursor: pointer;
}

.ui-kpi.is-clickable:hover {
  border-color: var(--border-strong);
  background-color: var(--bg-subtle);
}

.kpi-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.kpi-label {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  font-weight: 500;
}

.kpi-icon {
  color: var(--text-tertiary);
}

.kpi-main {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
}

.kpi-value {
  font-size: var(--text-kpi);
  font-weight: 600;
  line-height: 1.15;
  letter-spacing: -0.02em;
  color: var(--text-primary);
}

.tone-success .kpi-value {
  color: var(--success);
}

.tone-warning .kpi-value {
  color: var(--warning);
}

.tone-danger .kpi-value {
  color: var(--danger);
}

.tone-accent .kpi-value {
  color: var(--accent);
}

.kpi-trend {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.kpi-sub {
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}
</style>
