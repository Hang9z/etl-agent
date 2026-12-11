<script setup lang="ts">
import { computed } from "vue";
import { formatAbsoluteTime, formatRelativeTime } from "../../utils/format";

const props = defineProps<{
  value: string | null | undefined;
  fallback?: string;
}>();

const rel = computed(() => (props.value ? formatRelativeTime(props.value) : props.fallback || "-"));
const abs = computed(() => (props.value ? formatAbsoluteTime(props.value) : ""));
</script>

<template>
  <time class="ui-time tabular" :datetime="value || undefined" :title="abs">
    {{ rel }}
  </time>
</template>

<style scoped>
.ui-time {
  color: var(--text-secondary);
  font-size: var(--text-xs);
  white-space: nowrap;
}
</style>
