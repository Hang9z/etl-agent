import { ref } from "vue";
import { defineStore } from "pinia";
import { ApiError } from "../api/client";

export type ToastTone = "success" | "info" | "warning" | "danger" | "blocked";

export interface ToastItem {
  id: number;
  tone: ToastTone;
  title: string;
  detail?: string;
}

let seq = 1;

export const useToastStore = defineStore("toast", () => {
  const items = ref<ToastItem[]>([]);

  function push(tone: ToastTone, title: string, detail?: string, durationMs = 4200) {
    const id = seq++;
    items.value.push({ id, tone, title, detail });
    if (durationMs > 0) {
      window.setTimeout(() => dismiss(id), durationMs);
    }
    return id;
  }

  function dismiss(id: number) {
    items.value = items.value.filter((t) => t.id !== id);
  }

  function success(title: string, detail?: string) {
    return push("success", title, detail, 3800);
  }

  function info(title: string, detail?: string) {
    return push("info", title, detail, 3400);
  }

  function warning(title: string, detail?: string) {
    return push("warning", title, detail, 5200);
  }

  function error(err: unknown, fallbackTitle = "操作失败") {
    if (err instanceof ApiError) {
      const lowerType = err.type.toLowerCase();
      const isSecurityBlock =
        err.status === 403 ||
        err.status === 409 ||
        err.status === 422 ||
        lowerType.includes("sod") ||
        lowerType.includes("policy") ||
        lowerType.includes("gate") ||
        lowerType.includes("integrity") ||
        lowerType.includes("forbidden") ||
        err.detail.includes("四眼") ||
        err.detail.includes("门禁") ||
        err.detail.includes("阻断") ||
        err.detail.includes("拦截") ||
        err.detail.includes("SoD");
      if (isSecurityBlock) {
        return push("blocked", "已拦截 · 安全治理保护", err.detail, 6500);
      }
      return push("danger", fallbackTitle, err.detail, 5800);
    }
    const msg = err instanceof Error ? err.message : String(err);
    return push("danger", fallbackTitle, msg, 5500);
  }

  return {
    items,
    push,
    dismiss,
    success,
    info,
    warning,
    error,
  };
});
