<script setup lang="ts">
import { ref } from "vue";
import { ChevronDown, ChevronRight } from "lucide-vue-next";

const props = withDefaults(
  defineProps<{
    title?: string;
    subtitle?: string;
    collapsible?: boolean;
    defaultCollapsed?: boolean;
    padding?: "sm" | "md" | "none";
  }>(),
  {
    title: "",
    subtitle: "",
    collapsible: false,
    defaultCollapsed: false,
    padding: "md",
  }
);

const collapsed = ref(props.defaultCollapsed);
</script>

<template>
  <section class="ui-card" :class="[`pad-${padding}`]">
    <header v-if="title || $slots.header || $slots.actions" class="ui-card-header">
      <div class="ui-card-title-wrap">
        <button
          v-if="collapsible"
          type="button"
          class="collapse-btn"
          :aria-expanded="!collapsed"
          :aria-label="collapsed ? '展开面板' : '收起面板'"
          @click="collapsed = !collapsed"
        >
          <ChevronRight v-if="collapsed" :size="15" />
          <ChevronDown v-else :size="15" />
        </button>
        <div class="min-w-0">
          <slot name="header">
            <h3 v-if="title" class="ui-card-title">{{ title }}</h3>
            <p v-if="subtitle" class="ui-card-subtitle">{{ subtitle }}</p>
          </slot>
        </div>
      </div>
      <div v-if="$slots.actions" class="ui-card-actions">
        <slot name="actions" />
      </div>
    </header>
    <div v-show="!collapsed" class="ui-card-body">
      <slot />
    </div>
  </section>
</template>

<style scoped>
.ui-card {
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-card);
}

.pad-md {
  padding: var(--space-4) var(--space-5);
}

.pad-sm {
  padding: var(--space-3) var(--space-4);
}

.pad-none {
  padding: 0;
}

.pad-none .ui-card-header {
  padding: var(--space-4) var(--space-5) var(--space-3);
  margin-bottom: 0;
  border-bottom: 1px solid var(--border);
}

.ui-card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-4);
}

.ui-card-title-wrap {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  min-width: 0;
}

.min-w-0 {
  min-width: 0;
}

.ui-card-title {
  font-size: var(--text-md);
  font-weight: 600;
  color: var(--text-primary);
}

.ui-card-subtitle {
  margin-top: 2px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.ui-card-actions {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
}

.collapse-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  padding: 0;
}

.collapse-btn:hover {
  background: var(--bg-subtle);
  color: var(--text-primary);
}
</style>
