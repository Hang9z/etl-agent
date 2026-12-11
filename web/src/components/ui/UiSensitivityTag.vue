<script setup lang="ts">
import { computed } from "vue";
import { Lock } from "lucide-vue-next";
import { getSensitivityMeta } from "../../utils/labels";
import UiBadge from "./UiBadge.vue";

const props = defineProps<{
  level: string;
}>();

const meta = computed(() => getSensitivityMeta(props.level));
</script>

<template>
  <span v-if="meta.plain" class="plain-level" :title="level">
    {{ meta.label }}
  </span>
  <UiBadge v-else :tone="meta.tone" :title="level">
    <Lock v-if="level === 'L4_RESTRICTED' || level === 'L3_CONFIDENTIAL'" :size="11" />
    <span>{{ meta.label }}</span>
  </UiBadge>
</template>

<style scoped>
.plain-level {
  font-size: var(--text-xs);
  color: var(--text-tertiary);
}
</style>
