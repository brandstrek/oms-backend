import { useState } from "react";

export type Theme = "light" | "dark" | "system";
const KEY = "oms-theme";
const media = window.matchMedia("(prefers-color-scheme: dark)");
const saved = () => (localStorage.getItem(KEY) as Theme | null) ?? "system";

export function applyTheme(theme = saved()) {
  document.documentElement.classList.toggle("dark", theme === "dark" || (theme === "system" && media.matches));
}
media.addEventListener("change", () => applyTheme());

export function useTheme() {
  const [theme, set] = useState(saved);
  return [theme, (next: Theme) => { localStorage.setItem(KEY, next); applyTheme(next); set(next); }] as const;
}
