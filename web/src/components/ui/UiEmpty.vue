<script setup lang="ts">
import type { Component } from "vue";
import { Inbox } from "lucide-vue-next";

withDefaults(
  defineProps<{
    icon?: Component;
    title: string;
    description?: string;
    compact?: boolean;
  }>(),
  {
    icon: undefined,
    description: "",
    compact: false,
  }
);
</script>

<template>
  <div class="ui-empty" :class="{ 'is-compact': compact }">
    <div class="empty-icon">
      <component :is="icon || Inbox" :size="compact ? 20 : 24" />
    </div>
    <div class="empty-title">{{ title }}</div>
    <p v-if="description" class="empty-desc">{{ description }}</p>
    <div v-if="$slots.action" class="empty-action">
      <slot name="action" />
    </div>
  </div>
</template>

<style scoped>
.ui-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: var(--space-8) var(--space-4);
  border: 1px dashed var(--border);
  border-radius: var(--radius-card);
  background-color: var(--bg-surface);
}

.ui-empty.is-compact {
  padding: var(--space-5) var(--space-4);
}

.empty-icon {
  width: 40px;
  height: 40px;
  border-radius: var(--radius-card);
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  color: var(--text-tertiary);
  display: grid;
  place-items: center;
  margin-bottom: var(--space-3);
}

.empty-title {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--text-primary);
}

.empty-desc {
  margin-top: 4px;
  max-width: 420px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.empty-action {
  margin-top: var(--space-4);
}
</style>
