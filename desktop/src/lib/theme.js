import { useCallback, useEffect, useState } from "react";
import { inTauri } from "./api.js";

const KEY = "pokelab.theme";
const media = () => window.matchMedia?.("(prefers-color-scheme: dark)");

export function readThemePref() {
  try { return localStorage.getItem(KEY) || "system"; } catch { return "system"; }
}

export function resolveTheme(pref) {
  if (pref === "dark" || pref === "light") return pref;
  return media()?.matches === false ? "light" : "dark";
}

async function setNativeTheme(theme) {
  if (!inTauri) return;
  try {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    await getCurrentWindow().setTheme(theme);
  } catch { /* title bar keeps the system theme */ }
}

function apply(pref) {
  const resolved = resolveTheme(pref);
  const root = document.documentElement;
  root.setAttribute("data-theme", resolved);
  root.setAttribute("data-theme-pref", pref);
  root.style.backgroundColor = "";
  setNativeTheme(pref === "system" ? null : resolved);
  return resolved;
}

export function useTheme() {
  const [pref, setPref] = useState(readThemePref);
  useEffect(() => {
    apply(pref);
    const m = media();
    if (!m || pref !== "system") return;
    const on = () => apply("system");
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, [pref]);
  const set = useCallback((p) => {
    try { localStorage.setItem(KEY, p); } catch { /* convenience only */ }
    setPref(p);
  }, []);
  return [pref, set];
}
