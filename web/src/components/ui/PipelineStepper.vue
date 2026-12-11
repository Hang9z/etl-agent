<script setup lang="ts">
import { Check, XCircle } from "lucide-vue-next";

export type StepState = "done" | "active" | "blocked" | "pending";

export interface StepNode {
  key: string;
  label: string;
  state: StepState;
  hint?: string;
}

defineProps<{
  steps: StepNode[];
  compact?: boolean;
}>();
</script>

<template>
  <ol class="pipeline-stepper" :class="{ 'is-compact': compact }" aria-label="安全治理链进度">
    <li
      v-for="(step, idx) in steps"
      :key="step.key"
      class="step-item"
      :class="`state-${step.state}`"
      :title="step.hint || step.label"
    >
      <div class="step-node">
        <span class="step-dot">
          <Check v-if="step.state === 'done'" :size="11" />
          <XCircle v-else-if="step.state === 'blocked'" :size="11" />
          <span v-else class="dot-num tabular">{{ idx + 1 }}</span>
        </span>
        <span class="step-label">{{ step.label }}</span>
      </div>
      <span v-if="idx < steps.length - 1" class="step-line" aria-hidden="true" />
    </li>
  </ol>
</template>

<style scoped>
.pipeline-stepper {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 4px;
}

.step-item {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.step-node {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}

.is-compact .step-node {
  padding: 2px 6px;
  font-size: var(--text-2xs);
}

.step-dot {
  width: 16px;
  height: 16px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  font-size: 10px;
  font-weight: 600;
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
}

.step-line {
  width: 14px;
  height: 1px;
  background-color: var(--border-strong);
}

.is-compact .step-line {
  width: 8px;
}

.state-done .step-node {
  color: var(--text-primary);
  border-color: var(--success-border);
  background-color: var(--success-soft);
}

.state-done .step-dot {
  background-color: var(--success);
  border-color: var(--success);
  color: #ffffff;
}

.state-done .step-line {
  background-color: var(--success);
}

.state-active .step-node {
  color: var(--accent);
  border-color: var(--accent-border);
  background-color: var(--accent-soft);
  font-weight: 600;
}

.state-active .step-dot {
  border-color: var(--accent);
  color: var(--accent);
}

.state-blocked .step-node {
  color: var(--danger);
  border-color: var(--danger-border);
  background-color: var(--danger-soft);
  font-weight: 600;
}

.state-blocked .step-dot {
  background-color: var(--danger);
  border-color: var(--danger);
  color: #ffffff;
}
</style>
