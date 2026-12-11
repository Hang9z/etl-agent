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
    source: 44,
    transform: 280,
    quality_gate: 516,
    sink: 752,
    error_sink: 752,
  };
  const counters: Record<string, number> = {};
  return props.nodes.map((node) => {
    const colKey = node.node_type === "error_sink" ? "sink_col" : node.node_type;
    const idx = counters[colKey] || 0;
    counters[colKey] = idx + 1;
    const x = columns[node.node_type] ?? 280;
    const y = node.node_type === "error_sink" ? 185 : 36 + idx * 88;
    return { ...node, x, y, w: 186, h: 58 };
  });
});

const svgHeight = computed(() => {
  const maxY = Math.max(260, ...positionedNodes.value.map((n) => n.y + n.h + 36));
  return maxY;
});

const nodeMap = computed(() => {
  const map = new Map<string, (typeof positionedNodes.value)[number]>();
  for (const n of positionedNodes.value) map.set(n.id, n);
  return map;
});

function accentVarFor(type: string): string {
  if (type === "source") return "var(--info)";
  if (type === "transform") return "var(--accent)";
  if (type === "quality_gate") return "var(--warning)";
  if (type === "sink") return "var(--success)";
  return "var(--danger)";
}

function typeLabelFor(type: string): string {
  if (type === "source") return "SOURCE";
  if (type === "transform") return "TRANSFORM";
  if (type === "quality_gate") return "QUALITY GATE";
  if (type === "sink") return "SINK";
  if (type === "error_sink") return "ERROR SINK";
  return type.toUpperCase();
}
</script>

<template>
  <div class="dag-canvas">
    <svg class="dag-svg" :viewBox="`0 0 980 ${svgHeight}`">
      <defs>
        <marker id="dag-arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
          <path d="M0,0 L0,6 L7,3 z" class="arrow-head" />
        </marker>
      </defs>

      <g v-for="e in edges" :key="`${e.source}-${e.target}`">
        <template v-if="nodeMap.get(e.source) && nodeMap.get(e.target)">
          <line
            :x1="nodeMap.get(e.source)!.x + nodeMap.get(e.source)!.w"
            :y1="nodeMap.get(e.source)!.y + 29"
            :x2="nodeMap.get(e.target)!.x - 2"
            :y2="nodeMap.get(e.target)!.y + 29"
            class="dag-edge"
            marker-end="url(#dag-arrow)"
          />
          <text
            :x="(nodeMap.get(e.source)!.x + nodeMap.get(e.source)!.w + nodeMap.get(e.target)!.x) / 2"
            :y="(nodeMap.get(e.source)!.y + nodeMap.get(e.target)!.y) / 2 + 21"
            class="edge-label"
            text-anchor="middle"
          >
            {{ e.label }}
          </text>
        </template>
      </g>

      <g v-for="n in positionedNodes" :key="n.id" :transform="`translate(${n.x}, ${n.y})`">
        <rect :width="n.w" :height="n.h" rx="8" class="node-box" />
        <rect x="0" y="6" width="3" :height="n.h - 12" rx="1.5" :fill="accentVarFor(n.node_type)" />
        <text x="12" y="21" class="node-type" :fill="accentVarFor(n.node_type)">
          {{ typeLabelFor(n.node_type) }}
        </text>
        <text x="12" y="41" class="node-title">
          {{ n.label.length > 22 ? n.label.slice(0, 21) + "…" : n.label }}
        </text>
      </g>
    </svg>

    <div class="dag-legend">
      <span class="legend-item"><i style="background: var(--info)" />源端 Source</span>
      <span class="legend-item"><i style="background: var(--accent)" />转换 Transform</span>
      <span class="legend-item"><i style="background: var(--warning)" />质量门 Quality</span>
      <span class="legend-item"><i style="background: var(--success)" />目标 Sink</span>
      <span class="legend-item"><i style="background: var(--danger)" />异常分流 Error</span>
    </div>
  </div>
</template>

<style scoped>
.dag-canvas {
  overflow-x: auto;
  background-color: var(--bg-app);
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  padding: 12px;
}

.dag-svg {
  width: 100%;
  min-width: 0;
  height: auto;
  display: block;
}

.arrow-head {
  fill: var(--text-tertiary);
}

.dag-edge {
  stroke: var(--border-strong);
  stroke-width: 1.5;
}

.edge-label {
  fill: var(--text-secondary);
  font-size: 11px;
  font-family: var(--font-sans);
}

.node-box {
  fill: var(--bg-surface);
  stroke: var(--border-strong);
  stroke-width: 1;
}

.node-type {
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.04em;
  font-family: var(--font-mono);
}

.node-title {
  fill: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
  font-family: var(--font-sans);
}

.dag-legend {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px solid var(--border);
  margin-top: 6px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.legend-item i {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  display: inline-block;
}
</style>
