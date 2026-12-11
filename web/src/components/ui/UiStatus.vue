<script setup lang="ts">
import { computed } from "vue";
import { getStatusMeta } from "../../utils/labels";
import UiBadge from "./UiBadge.vue";

const props = withDefaults(
  defineProps<{
    status: string;
    showRaw?: boolean;
  }>(),
  {
    showRaw: false,
  }
);

const meta = computed(() => getStatusMeta(props.status));
</script>

<template>
  <span class="ui-status-wrap" :title="`状态码: ${status}`">
    <UiBadge :tone="meta.tone" dot :pulse="Boolean(meta.pulse)">
      <span>{{ meta.label }}</span>
    </UiBadge>
    <code v-if="showRaw" class="raw-code">{{ status }}</code>
  </span>
</template>

<style scoped>
.ui-status-wrap {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.raw-code {
  font-family: var(--font-mono);
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}
</style>
