<script setup lang="ts">
import { onBeforeUnmount, watch } from "vue";
import { X } from "lucide-vue-next";

const props = withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    subtitle?: string;
    width?: string;
  }>(),
  {
    subtitle: "",
    width: "520px",
  }
);

const emit = defineEmits<{
  close: [];
}>();

function onKeydown(e: KeyboardEvent) {
  if (e.key === "Escape" && props.open) {
    emit("close");
  }
}

watch(
  () => props.open,
  (val) => {
    if (val) {
      window.addEventListener("keydown", onKeydown);
    } else {
      window.removeEventListener("keydown", onKeydown);
    }
  },
  { immediate: true }
);

onBeforeUnmount(() => {
  window.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <Teleport to="body">
    <Transition name="drawer-fade">
      <div v-if="open" class="ui-drawer-backdrop" @click.self="emit('close')">
        <aside
          class="ui-drawer"
          :style="{ width, maxWidth: '94vw' }"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
        >
          <header class="drawer-header">
            <div class="min-w-0">
              <h3 class="drawer-title">{{ title }}</h3>
              <p v-if="subtitle" class="drawer-subtitle">{{ subtitle }}</p>
            </div>
            <button
              type="button"
              class="drawer-close"
              aria-label="关闭抽屉"
              @click="emit('close')"
            >
              <X :size="17" />
            </button>
          </header>
          <div class="drawer-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="drawer-footer">
            <slot name="footer" />
          </footer>
        </aside>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.ui-drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  background-color: var(--bg-overlay);
  display: flex;
  justify-content: flex-end;
}

.ui-drawer {
  height: 100%;
  background-color: var(--bg-surface);
  border-left: 1px solid var(--border-strong);
  box-shadow: var(--shadow-overlay);
  display: flex;
  flex-direction: column;
}

.drawer-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--border);
}

.min-w-0 {
  min-width: 0;
}

.drawer-title {
  font-size: var(--text-lg);
  font-weight: 600;
  color: var(--text-primary);
}

.drawer-subtitle {
  margin-top: 2px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.drawer-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--radius-control);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  flex-shrink: 0;
}

.drawer-close:hover {
  background: var(--bg-subtle);
  color: var(--text-primary);
}

.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-5);
}

.drawer-footer {
  padding: var(--space-3) var(--space-5);
  border-top: 1px solid var(--border);
  background-color: var(--bg-subtle);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
}

.drawer-fade-enter-active,
.drawer-fade-leave-active {
  transition: opacity var(--dur-ui) var(--ease-ui);
}

.drawer-fade-enter-from,
.drawer-fade-leave-to {
  opacity: 0;
}
</style>
