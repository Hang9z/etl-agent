<script setup lang="ts">
import { ref } from "vue";
import { Check, Copy } from "lucide-vue-next";
import { truncateHash } from "../../utils/format";

const props = withDefaults(
  defineProps<{
    value: string;
    head?: number;
    tail?: number;
    prefix?: string;
  }>(),
  {
    head: 6,
    tail: 4,
    prefix: "",
  }
);

const copied = ref(false);

async function copyHash() {
  if (!props.value) return;
  try {
    await navigator.clipboard.writeText(props.value);
    copied.value = true;
    window.setTimeout(() => {
      copied.value = false;
    }, 1600);
  } catch {
    // ignore clipboard failures in restricted environments
  }
}
</script>

<template>
  <button
    type="button"
    class="ui-hash"
    :title="`点击复制完整值：${value}`"
    :aria-label="`复制哈希 ${value}`"
    @click.stop="copyHash"
  >
    <span v-if="prefix" class="hash-prefix">{{ prefix }}</span>
    <code class="hash-text">{{ truncateHash(value, head, tail) }}</code>
    <Check v-if="copied" :size="12" class="icon-ok" />
    <Copy v-else :size="12" class="icon-copy" />
    <span v-if="copied" class="copied-tag">已复制</span>
  </button>
</template>

<style scoped>
.ui-hash {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 6px;
  border-radius: var(--radius-control);
  border: 1px solid var(--border);
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
  cursor: pointer;
  font-size: var(--text-xs);
  line-height: 1.3;
  transition: border-color var(--dur-ui) var(--ease-ui), color var(--dur-ui) var(--ease-ui);
}

.ui-hash:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.hash-prefix {
  color: var(--text-tertiary);
}

.hash-text {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.icon-copy {
  color: var(--text-tertiary);
}

.icon-ok {
  color: var(--success);
}

.copied-tag {
  font-size: var(--text-2xs);
  color: var(--success);
}
</style>
