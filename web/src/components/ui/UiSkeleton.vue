<script setup lang="ts">
withDefaults(
  defineProps<{
    variant?: "cards" | "panel" | "rows";
    count?: number;
  }>(),
  {
    variant: "rows",
    count: 4,
  }
);
</script>

<template>
  <div v-if="variant === 'cards'" class="sk-grid">
    <div v-for="i in count" :key="i" class="sk-card">
      <div class="sk-bar w-40" />
      <div class="sk-bar h-lg w-60" />
      <div class="sk-bar w-80" />
    </div>
  </div>
  <div v-else-if="variant === 'panel'" class="sk-panel">
    <div class="sk-bar w-40" />
    <div class="sk-bar w-90" />
    <div class="sk-bar w-70" />
    <div class="sk-bar w-85" />
  </div>
  <div v-else class="sk-rows">
    <div v-for="i in count" :key="i" class="sk-row">
      <div class="sk-bar w-25" />
      <div class="sk-bar w-50" />
      <div class="sk-bar w-20" />
    </div>
  </div>
</template>

<style scoped>
.sk-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-4);
}

@media (max-width: 1120px) {
  .sk-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.sk-card,
.sk-panel {
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-card);
  padding: var(--space-4) var(--space-5);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.sk-rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.sk-row {
  display: flex;
  gap: 12px;
  padding: 10px 12px;
  background-color: var(--bg-surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
}

.sk-bar {
  height: 12px;
  border-radius: 4px;
  background: linear-gradient(
    90deg,
    var(--bg-subtle) 25%,
    var(--bg-elevated) 50%,
    var(--bg-subtle) 75%
  );
  background-size: 200% 100%;
  animation: sk-shimmer 1.4s ease-in-out infinite;
}

.h-lg {
  height: 24px;
}

.w-20 { width: 20%; }
.w-25 { width: 25%; }
.w-40 { width: 40%; }
.w-50 { width: 50%; }
.w-60 { width: 60%; }
.w-70 { width: 70%; }
.w-80 { width: 80%; }
.w-85 { width: 85%; }
.w-90 { width: 90%; }

@keyframes sk-shimmer {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}
</style>
