<script setup lang="ts">
defineProps<{
  label?: string;
  hint?: string;
  error?: string;
  required?: boolean;
}>();
</script>

<template>
  <div class="ui-field">
    <label v-if="label" class="field-label">
      <span>{{ label }}</span>
      <span v-if="required" class="field-req">*</span>
    </label>
    <slot />
    <p v-if="error" class="field-error">{{ error }}</p>
    <p v-else-if="hint" class="field-hint">{{ hint }}</p>
  </div>
</template>

<style scoped>
.ui-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.field-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-secondary);
}

.field-req {
  color: var(--danger);
}

.field-hint {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.field-error {
  font-size: var(--text-2xs);
  color: var(--danger);
}
</style>
