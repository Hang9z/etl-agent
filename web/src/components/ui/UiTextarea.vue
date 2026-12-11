<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue: string;
    rows?: number;
    placeholder?: string;
    disabled?: boolean;
    mono?: boolean;
    ariaLabel?: string;
  }>(),
  {
    rows: 4,
    placeholder: "",
    disabled: false,
    mono: false,
    ariaLabel: undefined,
  }
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();
</script>

<template>
  <textarea
    class="ui-textarea"
    :class="{ mono }"
    :rows="rows"
    :value="modelValue"
    :placeholder="placeholder"
    :disabled="disabled"
    :aria-label="ariaLabel"
    @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
  />
</template>

<style scoped>
.ui-textarea {
  width: 100%;
  padding: 8px 10px;
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  color: var(--text-primary);
  font-size: var(--text-sm);
  line-height: 1.5;
  resize: vertical;
  transition: border-color var(--dur-ui) var(--ease-ui);
}

.ui-textarea.mono {
  font-size: var(--text-xs);
  line-height: 1.55;
}

.ui-textarea::placeholder {
  color: var(--text-tertiary);
}

.ui-textarea:focus {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}
</style>
