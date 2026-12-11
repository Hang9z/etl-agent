<script setup lang="ts">
import { onBeforeUnmount, watch } from "vue";
import { AlertTriangle, X } from "lucide-vue-next";
import UiButton from "./UiButton.vue";

const props = withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    description?: string;
    confirmLabel?: string;
    cancelLabel?: string;
    danger?: boolean;
    loading?: boolean;
    confirmDisabled?: boolean;
    hideFooter?: boolean;
    width?: string;
  }>(),
  {
    description: "",
    confirmLabel: "确认",
    cancelLabel: "取消",
    danger: false,
    loading: false,
    confirmDisabled: false,
    hideFooter: false,
    width: "460px",
  }
);

const emit = defineEmits<{
  close: [];
  confirm: [];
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
    <Transition name="dialog-fade">
      <div v-if="open" class="ui-dialog-backdrop" @click.self="emit('close')">
        <div
          class="ui-dialog"
          :style="{ width, maxWidth: '92vw' }"
          role="dialog"
          aria-modal="true"
          :aria-label="title"
        >
          <header class="dialog-header">
            <div class="dialog-title-row">
              <div v-if="danger" class="danger-icon">
                <AlertTriangle :size="16" />
              </div>
              <div>
                <h3 class="dialog-title">{{ title }}</h3>
                <p v-if="description" class="dialog-desc">{{ description }}</p>
              </div>
            </div>
            <button
              type="button"
              class="dialog-close"
              aria-label="关闭对话框"
              @click="emit('close')"
            >
              <X :size="16" />
            </button>
          </header>

          <div v-if="$slots.default" class="dialog-body">
            <slot />
          </div>

          <footer v-if="!hideFooter" class="dialog-footer">
            <slot name="footer">
              <UiButton variant="ghost" @click="emit('close')">{{ cancelLabel }}</UiButton>
              <UiButton
                :variant="danger ? 'danger' : 'primary'"
                :loading="loading"
                :disabled="confirmDisabled"
                @click="emit('confirm')"
              >
                {{ confirmLabel }}
              </UiButton>
            </slot>
          </footer>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.ui-dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: 70;
  background-color: var(--bg-overlay);
  display: grid;
  place-items: center;
  padding: var(--space-4);
}

.ui-dialog {
  background-color: var(--bg-surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-card);
  box-shadow: var(--shadow-overlay);
  overflow: hidden;
}

.dialog-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--border);
}

.dialog-title-row {
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
}

.danger-icon {
  width: 30px;
  height: 30px;
  border-radius: var(--radius-control);
  background-color: var(--danger-soft);
  border: 1px solid var(--danger-border);
  color: var(--danger);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.dialog-title {
  font-size: var(--text-md);
  font-weight: 600;
  color: var(--text-primary);
}

.dialog-desc {
  margin-top: 4px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
  line-height: 1.5;
}

.dialog-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: var(--radius-control);
  border: none;
  background: transparent;
  color: var(--text-tertiary);
  cursor: pointer;
}

.dialog-close:hover {
  background-color: var(--bg-subtle);
  color: var(--text-primary);
}

.dialog-body {
  padding: var(--space-4) var(--space-5);
}

.dialog-footer {
  padding: var(--space-3) var(--space-5);
  background-color: var(--bg-subtle);
  border-top: 1px solid var(--border);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
}

.dialog-fade-enter-active,
.dialog-fade-leave-active {
  transition: opacity var(--dur-ui) var(--ease-ui);
}

.dialog-fade-enter-from,
.dialog-fade-leave-to {
  opacity: 0;
}
</style>
