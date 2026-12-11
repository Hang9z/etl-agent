<script setup lang="ts">
export interface TabItem {
  key: string;
  label: string;
  badge?: string | number;
  tone?: "neutral" | "danger" | "warning" | "success";
}

defineProps<{
  tabs: TabItem[];
  modelValue: string;
}>();

const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();
</script>

<template>
  <div class="ui-tabs" role="tablist">
    <button
      v-for="tab in tabs"
      :key="tab.key"
      type="button"
      role="tab"
      :aria-selected="modelValue === tab.key"
      class="ui-tab"
      :class="{ 'is-active': modelValue === tab.key }"
      @click="emit('update:modelValue', tab.key)"
    >
      <span>{{ tab.label }}</span>
      <span
        v-if="tab.badge !== undefined && tab.badge !== ''"
        class="tab-badge tabular"
        :class="`tone-${tab.tone || 'neutral'}`"
      >
        {{ tab.badge }}
      </span>
    </button>
  </div>
</template>

<style scoped>
.ui-tabs {
  display: flex;
  align-items: center;
  gap: 2px;
  border-bottom: 1px solid var(--border);
  overflow-x: auto;
}

.ui-tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 9px 14px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-sm);
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: color var(--dur-ui) var(--ease-ui);
}

.ui-tab:hover {
  color: var(--text-primary);
}

.ui-tab.is-active {
  color: var(--text-primary);
}

.ui-tab.is-active::after {
  content: "";
  position: absolute;
  left: 8px;
  right: 8px;
  bottom: -1px;
  height: 2px;
  border-radius: 2px 2px 0 0;
  background-color: var(--accent);
}

.tab-badge {
  padding: 1px 6px;
  border-radius: var(--radius-pill);
  font-size: var(--text-2xs);
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
}

.tab-badge.tone-danger {
  background-color: var(--danger-soft);
  color: var(--danger);
}

.tab-badge.tone-warning {
  background-color: var(--warning-soft);
  color: var(--warning);
}

.tab-badge.tone-success {
  background-color: var(--success-soft);
  color: var(--success);
}
</style>
