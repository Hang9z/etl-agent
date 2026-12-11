import { ref, watch } from "vue";
import { defineStore } from "pinia";

export type ThemeMode = "dark" | "light";

const STORAGE_KEY = "etl_console_theme";

function readInitialTheme(): ThemeMode {
  const saved = localStorage.getItem(STORAGE_KEY);
  return saved === "light" ? "light" : "dark";
}

function applyThemeAttr(mode: ThemeMode) {
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-theme", mode);
  }
}

export const useThemeStore = defineStore("theme", () => {
  const theme = ref<ThemeMode>(readInitialTheme());
  applyThemeAttr(theme.value);

  watch(theme, (val) => {
    localStorage.setItem(STORAGE_KEY, val);
    applyThemeAttr(val);
  });

  function toggleTheme() {
    theme.value = theme.value === "dark" ? "light" : "dark";
  }

  function setTheme(mode: ThemeMode) {
    theme.value = mode;
  }

  return {
    theme,
    toggleTheme,
    setTheme,
  };
});
