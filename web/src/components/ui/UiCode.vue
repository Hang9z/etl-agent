<script setup lang="ts">
import { computed, ref } from "vue";
import { Check, Copy } from "lucide-vue-next";

const props = withDefaults(
  defineProps<{
    code?: string;
    lines?: string[];
    language?: "hocon" | "json" | "diff" | "text";
    maxHeight?: string;
    showLineNumbers?: boolean;
    title?: string;
  }>(),
  {
    code: "",
    lines: undefined,
    language: "text",
    maxHeight: "380px",
    showLineNumbers: true,
    title: "",
  }
);

const copied = ref(false);

interface TokenSegment {
  text: string;
  cls: string;
}

interface RenderedLine {
  no: number;
  kind: "add" | "del" | "hunk" | "normal";
  segments: TokenSegment[];
}

function tokenizeLine(raw: string, language: string): TokenSegment[] {
  if (language === "diff") {
    if (raw.includes("${SECRET_REF:")) {
      return highlightSecrets(raw, "");
    }
    return [{ text: raw, cls: "" }];
  }

  if (language === "hocon" || language === "json") {
    const trimmed = raw.trimStart();
    if (trimmed.startsWith("#") || trimmed.startsWith("//")) {
      return [{ text: raw, cls: "tok-comment" }];
    }

    // Match key = value or "key": value
    const eqIdx = raw.indexOf("=");
    const colonIdx = raw.indexOf(":");
    const sepIdx =
      language === "hocon" && eqIdx > -1
        ? eqIdx
        : colonIdx > -1 && !raw.slice(0, colonIdx).includes('"')
        ? -1
        : colonIdx;

    if (sepIdx > -1) {
      const lhs = raw.slice(0, sepIdx);
      const sep = raw[sepIdx];
      const rhs = raw.slice(sepIdx + 1);
      return [
        { text: lhs, cls: "tok-key" },
        { text: sep, cls: "tok-punct" },
        ...highlightValue(rhs),
      ];
    }

    return highlightValue(raw);
  }

  return highlightSecrets(raw, "");
}

function highlightSecrets(text: string, baseCls: string): TokenSegment[] {
  const re = /(\$\{SECRET_REF:[^}]+\})/g;
  const parts = text.split(re);
  const out: TokenSegment[] = [];
  for (const part of parts) {
    if (!part) continue;
    if (part.startsWith("${SECRET_REF:") && part.endsWith("}")) {
      out.push({ text: part, cls: "tok-secret" });
    } else {
      out.push({ text: part, cls: baseCls });
    }
  }
  return out.length ? out : [{ text, cls: baseCls }];
}

function highlightValue(raw: string): TokenSegment[] {
  const secretSplit = raw.split(/(\$\{SECRET_REF:[^}]+\})/g);
  const segments: TokenSegment[] = [];
  for (const chunk of secretSplit) {
    if (!chunk) continue;
    if (chunk.startsWith("${SECRET_REF:") && chunk.endsWith("}")) {
      segments.push({ text: chunk, cls: "tok-secret" });
    } else if (/"[^"]*"/.test(chunk)) {
      const strParts = chunk.split(/("[^"]*")/g);
      for (const sp of strParts) {
        if (!sp) continue;
        if (sp.startsWith('"') && sp.endsWith('"')) {
          segments.push({ text: sp, cls: "tok-string" });
        } else if (/^\s*-?\d+(\.\d+)?\s*,?\s*$/.test(sp)) {
          segments.push({ text: sp, cls: "tok-number" });
        } else {
          segments.push({ text: sp, cls: "" });
        }
      }
    } else if (/^\s*-?\d+(\.\d+)?\s*,?\s*$/.test(chunk)) {
      segments.push({ text: chunk, cls: "tok-number" });
    } else {
      segments.push({ text: chunk, cls: "" });
    }
  }
  return segments.length ? segments : [{ text: raw, cls: "" }];
}

const rawLines = computed<string[]>(() => {
  if (props.lines) return props.lines;
  return (props.code || "").split(/\r?\n/);
});

const renderedLines = computed<RenderedLine[]>(() => {
  return rawLines.value.map((line, idx) => {
    let kind: RenderedLine["kind"] = "normal";
    if (props.language === "diff") {
      if (line.startsWith("+") && !line.startsWith("+++")) kind = "add";
      else if (line.startsWith("-") && !line.startsWith("---")) kind = "del";
      else if (line.startsWith("@@") || line.startsWith("+++") || line.startsWith("---")) kind = "hunk";
    }
    return {
      no: idx + 1,
      kind,
      segments: tokenizeLine(line, props.language),
    };
  });
});

async function copyCode() {
  const text = rawLines.value.join("\n");
  try {
    await navigator.clipboard.writeText(text);
    copied.value = true;
    window.setTimeout(() => {
      copied.value = false;
    }, 1600);
  } catch {
    // ignore
  }
}
</script>

<template>
  <div class="ui-code">
    <div class="code-toolbar">
      <div class="code-meta">
        <span v-if="title" class="code-title">{{ title }}</span>
        <span class="code-lang mono">{{ language.toUpperCase() }}</span>
        <span class="code-lines tertiary tabular">{{ rawLines.length }} 行</span>
      </div>
      <div class="code-actions">
        <slot name="actions" />
        <button type="button" class="copy-btn" aria-label="复制代码" @click="copyCode">
          <Check v-if="copied" :size="13" class="ok" />
          <Copy v-else :size="13" />
          <span>{{ copied ? "已复制" : "复制" }}</span>
        </button>
      </div>
    </div>

    <div class="code-scroll" :style="{ maxHeight }">
      <div class="code-table">
        <div
          v-for="row in renderedLines"
          :key="row.no"
          class="code-line"
          :class="`kind-${row.kind}`"
        >
          <span v-if="showLineNumbers" class="line-no tabular">{{ row.no }}</span>
          <span class="line-content">
            <template v-if="row.segments.length">
              <span v-for="(seg, idx) in row.segments" :key="idx" :class="seg.cls">
                {{ seg.text }}
              </span>
            </template>
            <template v-else>&nbsp;</template>
          </span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ui-code {
  border: 1px solid var(--border);
  border-radius: var(--radius-control);
  background-color: var(--bg-app);
  overflow: hidden;
}

.code-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: 6px 10px;
  background-color: var(--bg-subtle);
  border-bottom: 1px solid var(--border);
}

.code-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.code-title {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-primary);
}

.code-lang {
  font-size: var(--text-2xs);
  color: var(--text-tertiary);
}

.code-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.copy-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 4px;
  border: 1px solid var(--border);
  background-color: var(--bg-surface);
  color: var(--text-secondary);
  font-size: var(--text-2xs);
  cursor: pointer;
}

.copy-btn:hover {
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.copy-btn .ok {
  color: var(--success);
}

.code-scroll {
  overflow: auto;
  font-family: var(--font-mono);
  font-size: var(--text-xs);
  line-height: 1.6;
}

.code-table {
  display: table;
  width: 100%;
  padding: 6px 0;
}

.code-line {
  display: table-row;
}

.code-line.kind-add {
  background-color: var(--diff-add-bg);
}

.code-line.kind-add .line-content {
  color: var(--success);
}

.code-line.kind-del {
  background-color: var(--diff-del-bg);
}

.code-line.kind-del .line-content {
  color: var(--danger);
}

.code-line.kind-hunk .line-content {
  color: var(--info);
}

.line-no {
  display: table-cell;
  width: 42px;
  padding: 0 10px 0 8px;
  text-align: right;
  color: var(--text-tertiary);
  user-select: none;
  vertical-align: top;
}

.line-content {
  display: table-cell;
  padding-right: 12px;
  white-space: pre;
  color: var(--text-primary);
}

.tok-key {
  color: var(--code-key);
}

.tok-string {
  color: var(--code-string);
}

.tok-number {
  color: var(--code-number);
}

.tok-comment {
  color: var(--code-comment);
}

.tok-punct {
  color: var(--text-tertiary);
}

.tok-secret {
  color: var(--code-secret);
  background-color: var(--accent-soft);
  border-radius: 3px;
  padding: 0 3px;
  font-weight: 600;
}
</style>
