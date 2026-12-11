<script setup lang="ts" generic="T extends Record<string, any>">
export interface TableColumn {
  key: string;
  label: string;
  align?: "left" | "right" | "center";
  width?: string;
}

withDefaults(
  defineProps<{
    columns: TableColumn[];
    rows: T[];
    rowKey?: string;
    selectedKey?: string | number | null;
    clickable?: boolean;
    maxHeight?: string;
    dense?: boolean;
  }>(),
  {
    rowKey: "id",
    selectedKey: null,
    clickable: false,
    maxHeight: "",
    dense: false,
  }
);

const emit = defineEmits<{
  rowClick: [row: T];
}>();

function getKey(row: T, idx: number, rowKey: string): string | number {
  const val = row[rowKey];
  return typeof val === "string" || typeof val === "number" ? val : idx;
}
</script>

<template>
  <div class="ui-table-wrap" :style="maxHeight ? { maxHeight, overflowY: 'auto' } : undefined">
    <table class="ui-table" :class="{ 'is-dense': dense }">
      <thead>
        <tr>
          <th
            v-for="col in columns"
            :key="col.key"
            :style="{
              textAlign: col.align || 'left',
              width: col.width,
            }"
          >
            {{ col.label }}
          </th>
        </tr>
      </thead>
      <tbody>
        <tr v-if="rows.length === 0">
          <td :colspan="columns.length" class="empty-cell">
            <slot name="empty">
              <div class="empty-default">暂无数据</div>
            </slot>
          </td>
        </tr>
        <tr
          v-for="(row, idx) in rows"
          :key="getKey(row, idx, rowKey)"
          :class="{
            'is-clickable': clickable,
            'is-selected': selectedKey !== null && getKey(row, idx, rowKey) === selectedKey,
          }"
          @click="clickable ? emit('rowClick', row) : undefined"
        >
          <td
            v-for="col in columns"
            :key="col.key"
            :style="{ textAlign: col.align || 'left' }"
            :class="{ tabular: col.align === 'right' }"
          >
            <slot :name="`cell-${col.key}`" :row="row" :value="row[col.key]" :index="idx">
              {{ row[col.key] ?? "-" }}
            </slot>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.ui-table-wrap {
  width: 100%;
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  background-color: var(--bg-surface);
}

.ui-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-sm);
}

.ui-table th {
  position: sticky;
  top: 0;
  z-index: 2;
  background-color: var(--bg-subtle);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 600;
  padding: 9px 12px;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}

.ui-table td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  vertical-align: middle;
  color: var(--text-primary);
}

.ui-table.is-dense th {
  padding: 7px 10px;
}

.ui-table.is-dense td {
  padding: 7px 10px;
  font-size: var(--text-xs);
}

.ui-table tbody tr:last-child td {
  border-bottom: none;
}

.ui-table tbody tr:hover td {
  background-color: var(--bg-subtle);
}

.ui-table tbody tr.is-clickable {
  cursor: pointer;
}

.ui-table tbody tr.is-selected td {
  background-color: var(--accent-soft);
}

.empty-cell {
  padding: var(--space-6) var(--space-4) !important;
  text-align: center !important;
  background-color: transparent !important;
}

.empty-default {
  color: var(--text-tertiary);
  font-size: var(--text-xs);
}
</style>
