<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue: string | number | null | undefined;
    disabled?: boolean;
    size?: "sm" | "md";
    ariaLabel?: string;
  }>(),
  {
    disabled: false,
    size: "md",
    ariaLabel: undefined,
  }
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
}>();

function onChange(event: Event) {
  emit("update:modelValue", (event.target as HTMLSelectElement).value);
}
</script>

<template>
  <select
    class="ui-select"
    :class="[`s-${size}`]"
    :value="modelValue ?? ''"
    :disabled="disabled"
    :aria-label="ariaLabel"
    @change="onChange"
  >
    <slot />
  </select>
</template>

<style scoped>
.ui-select {
  width: 100%;
  padding: 0 10px;
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  color: var(--text-primary);
  cursor: pointer;
  transition: border-color var(--dur-ui) var(--ease-ui);
}

.ui-select.s-md {
  height: 34px;
  font-size: var(--text-sm);
}

.ui-select.s-sm {
  height: 28px;
  font-size: var(--text-xs);
}

.ui-select:focus {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}

.ui-select:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
