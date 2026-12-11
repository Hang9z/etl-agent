<script setup lang="ts">
import { computed } from "vue";
import { ShieldAlert, ShieldCheck, AlertTriangle } from "lucide-vue-next";
import { getRiskMeta } from "../../utils/labels";
import UiBadge from "./UiBadge.vue";

const props = defineProps<{
  risk: string;
}>();

const meta = computed(() => getRiskMeta(props.risk));
</script>

<template>
  <UiBadge :tone="meta.tone" :outlined="Boolean(meta.outlined)" :title="risk">
    <ShieldAlert v-if="risk === 'P0_CRITICAL' || risk === 'P1_HIGH'" :size="12" />
    <AlertTriangle v-else-if="risk === 'P2_MEDIUM'" :size="12" />
    <ShieldCheck v-else :size="12" />
    <span>{{ meta.label }}</span>
  </UiBadge>
</template>
