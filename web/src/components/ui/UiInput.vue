<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue: string | number;
    type?: string;
    placeholder?: string;
    required?: boolean;
    disabled?: boolean;
    min?: number | string;
    max?: number | string;
    step?: number | string;
    mono?: boolean;
    ariaLabel?: string;
  }>(),
  {
    type: "text",
    placeholder: "",
    required: false,
    disabled: false,
    min: undefined,
    max: undefined,
    step: undefined,
    mono: false,
    ariaLabel: undefined,
  }
);

const emit = defineEmits<{
  "update:modelValue": [value: string | number];
}>();

function onInput(event: Event) {
  const el = event.target as HTMLInputElement;
  emit("update:modelValue", el.type === "number" ? Number(el.value) : el.value);
}
</script>

<template>
  <input
    class="ui-input"
    :class="{ mono }"
    :type="type"
    :value="modelValue"
    :placeholder="placeholder"
    :required="required"
    :disabled="disabled"
    :min="min"
    :max="max"
    :step="step"
    :aria-label="ariaLabel"
    @input="onInput"
  />
</template>

<style scoped>
.ui-input {
  width: 100%;
  height: 34px;
  padding: 0 10px;
  background-color: var(--bg-subtle);
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  color: var(--text-primary);
  font-size: var(--text-sm);
  transition: border-color var(--dur-ui) var(--ease-ui), background-color var(--dur-ui) var(--ease-ui);
}

.ui-input::placeholder {
  color: var(--text-tertiary);
}

.ui-input:focus {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 2px var(--accent-soft);
}

.ui-input:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
