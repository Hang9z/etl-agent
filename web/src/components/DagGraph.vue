<script setup lang="ts">
import { computed } from "vue";

interface DagNode {
  id: string;
  node_type: string;
  label: string;
  table_name: string;
}

interface DagEdge {
  source: string;
  target: string;
  label: string;
}

const props = defineProps<{
  nodes: DagNode[];
  edges: DagEdge[];
}>();

const positionedNodes = computed(() => {
  const columns: Record<string, number> = {
    source: 60,
    transform: 290,
    quality_gate: 520,
    sink: 770,
    error_sink: 770,
  };
  const counters: Record<string, number> = {};
  return props.nodes.map((node) => {
    const colKey = node.node_type === "error_sink" ? "sink_col" : node.node_type;
    const idx = counters[colKey] || 0;
    counters[colKey] = idx + 1;
    const x = columns[node.node_type] ?? 290;
    const y = node.node_type === "error_sink" ? 190 : 40 + idx * 95;
    return { ...node, x, y, w: 175, h: 58 };
  });
});

const nodeMap = computed(() => {
  const map = new Map<string, (typeof positionedNodes.value)[number]>();
  for (const n of positionedNodes.value) map.set(n.id, n);
  return map;
});

function colorFor(type: string): string {
  if (type === "source") return "#0284c7";
  if (type === "transform") return "#7c3aed";
  if (type === "quality_gate") return "#d97706";
  if (type === "sink") return "#059669";
  return "#dc2626";
}
</script>

<template>
  <div style="overflow-x: auto; background: #070c18; border: 1px solid var(--border); border-radius: 10px; padding: 12px">
    <svg width="980" height="290" viewBox="0 0 980 290">
      <defs>
        <marker id="arrow" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto">
          <path d="M0,0 L0,6 L9,3 z" fill="#64748b" />
        </marker>
      </defs>

      <g v-for="e in edges" :key="`${e.source}-${e.target}`">
        <template v-if="nodeMap.get(e.source) && nodeMap.get(e.target)">
          <line
            :x1="nodeMap.get(e.source)!.x + nodeMap.get(e.source)!.w"
            :y1="nodeMap.get(e.source)!.y + 29"
            :x2="nodeMap.get(e.target)!.x"
            :y2="nodeMap.get(e.target)!.y + 29"
            stroke="#64748b"
            stroke-width="2"
            marker-end="url(#arrow)"
          />
          <text
            :x="(nodeMap.get(e.source)!.x + nodeMap.get(e.source)!.w + nodeMap.get(e.target)!.x) / 2"
            :y="(nodeMap.get(e.source)!.y + nodeMap.get(e.target)!.y) / 2 + 22"
            fill="#94a3b8"
            font-size="11"
            text-anchor="middle"
          >
            {{ e.label }}
          </text>
        </template>
      </g>

      <g v-for="n in positionedNodes" :key="n.id" :transform="`translate(${n.x}, ${n.y})`">
        <rect
          :width="n.w"
          :height="n.h"
          rx="9"
          fill="#111a2e"
          :stroke="colorFor(n.node_type)"
          stroke-width="2"
        />
        <text x="12" y="23" :fill="colorFor(n.node_type)" font-size="11" font-weight="700">
          {{ n.node_type.toUpperCase() }}
        </text>
        <text x="12" y="43" fill="#e2e8f0" font-size="12">
          {{ n.label.length > 21 ? n.label.slice(0, 20) + "…" : n.label }}
        </text>
      </g>
    </svg>
  </div>
</template>
