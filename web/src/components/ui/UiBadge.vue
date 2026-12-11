<script setup lang="ts">
import type { SemanticTone } from "../../utils/labels";

withDefaults(
  defineProps<{
    tone?: SemanticTone;
    dot?: boolean;
    outlined?: boolean;
    pulse?: boolean;
    mono?: boolean;
  }>(),
  {
    tone: "neutral",
    dot: false,
    outlined: false,
    pulse: false,
    mono: false,
  }
);
</script>

<template>
  <span class="ui-badge" :class="[`tone-${tone}`, { 'is-outlined': outlined, mono }]">
    <span v-if="dot" class="ui-badge-dot" :class="{ 'is-pulse': pulse }" />
    <slot />
  </span>
</template>

<style scoped>
.ui-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: var(--radius-pill);
  font-size: var(--text-xs);
  line-height: 1.4;
  font-weight: 500;
  white-space: nowrap;
  border: 1px solid transparent;
}

.ui-badge-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background-color: currentColor;
  flex-shrink: 0;
}

.ui-badge-dot.is-pulse {
  animation: dot-pulse 1.6s ease-in-out infinite;
}

@keyframes dot-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.4;
    transform: scale(0.8);
  }
}

.tone-neutral {
  background-color: var(--neutral-soft);
  border-color: var(--neutral-border);
  color: var(--text-secondary);
}

.tone-success {
  background-color: var(--success-soft);
  border-color: var(--success-border);
  color: var(--success);
}

.tone-warning {
  background-color: var(--warning-soft);
  border-color: var(--warning-border);
  color: var(--warning);
}

.tone-danger {
  background-color: var(--danger-soft);
  border-color: var(--danger-border);
  color: var(--danger);
}

.tone-danger.is-outlined {
  background-color: transparent;
  border: 1.5px solid var(--danger);
  color: var(--danger);
  font-weight: 600;
}

.tone-info {
  background-color: var(--info-soft);
  border-color: var(--info-border);
  color: var(--info);
}

.tone-accent {
  background-color: var(--accent-soft);
  border-color: var(--accent-border);
  color: var(--accent);
}
</style>
