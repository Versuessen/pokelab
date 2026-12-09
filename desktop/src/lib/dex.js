// Pokédex data and pixel icons for the team builder, library and results.
//
// Icons are Showdown's own menu sprites, downloaded by the backend into the
// data folder on first start (and retried in the background if that failed).
import { createContext, createElement, useContext, useEffect, useState } from "react";
import { api } from "./api.js";

export const toID = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");

export const STATS = ["hp", "atk", "def", "spa", "spd", "spe"];
export const STAT_LABEL = { hp: "HP", atk: "Atk", def: "Def", spa: "SpA", spd: "SpD", spe: "Spe" };

export const TYPE_COLOR = {
  Normal: "#9fa19f", Fire: "#e62829", Water: "#2980ef", Electric: "#fac000", Grass: "#3fa129",
  Ice: "#3dcef3", Fighting: "#ff8000", Poison: "#9141cb", Ground: "#915121", Flying: "#81b9ef",
  Psychic: "#ef4179", Bug: "#91a119", Rock: "#afa981", Ghost: "#704170", Dragon: "#5060e1",
  Dark: "#624d4e", Steel: "#60a1b8", Fairy: "#ef70ef", Stellar: "#40b5a5",
};

// Icon sheets come through the same channel as all other data (no file paths,
// no asset protocol) and are kept as in-memory blob: URLs.
async function sheetUrl(name) {
  const r = await api("GET", `/api/icon-sheet/${name}`);
  const bin = atob(r.png);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
}

const EMPTY_ICONS = { species: {}, items: {}, sheet: null, itemSheet: null, error: null, downloading: false };
const IconCtx = createContext(EMPTY_ICONS);
export const useIcons = () => useContext(IconCtx);

/** Loads the icon map once the backend is ready, and keeps asking while the
 *  icons are still downloading (the backend retries a failed download). */
export function IconProvider({ ready, children }) {
  const [v, setV] = useState(EMPTY_ICONS);
  useEffect(() => {
    if (!ready) return;
    let stop = false, timer, version = -1, urls = [];
    const load = async () => {
      try {
        const m = await api("GET", "/api/iconmap");
        if (stop) return;
        if (m.ready && m.version !== version) {
          const [sheet, itemSheet] = await Promise.all([sheetUrl("pokemonicons-sheet.png"), sheetUrl("itemicons-sheet.png")]);
          if (stop) { URL.revokeObjectURL(sheet); URL.revokeObjectURL(itemSheet); return; }
          urls.forEach((u) => URL.revokeObjectURL(u));
          urls = [sheet, itemSheet];
          version = m.version;
          setV({ species: m.species || {}, items: m.items || {}, sheet, itemSheet, error: null, downloading: false });
        } else if (!m.ready) {
          setV((o) => ({ ...o, species: m.species || {}, items: m.items || {}, error: m.error || null, downloading: !!m.downloading }));
        }
        timer = setTimeout(load, m.ready ? 10 * 60_000 : 6000);
      } catch { if (!stop) timer = setTimeout(load, 5000); }
    };
    load();
    return () => { stop = true; clearTimeout(timer); urls.forEach((u) => URL.revokeObjectURL(u)); };
  }, [ready]);
  return createElement(IconCtx.Provider, { value: v }, children);
}

/** Icon number for a species name; Megas and formes fall back to the base species. */
export function iconNum(map, species) {
  const id = toID(species);
  if (map[id] != null) return map[id];
  const base = toID(String(species || "").split("-")[0]);
  return map[base] ?? 0;
}

// ---------------------------------------------------------------- format pools
const pools = new Map();
const movepools = new Map();

export function usePool(format) {
  const [pool, setPool] = useState(() => pools.get(format) || null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!format) return;
    if (pools.has(format)) { setPool(pools.get(format)); setError(null); return; }
    let stop = false;
    setPool(null);
    setError(null);
    api("GET", `/api/pool?format=${encodeURIComponent(format)}`)
      .then((p) => {
        const bySpecies = Object.fromEntries((p.species || []).map((s) => [s.name, s]));
        const byItem = Object.fromEntries((p.items || []).map((i) => [i.name, i]));
        const v = { species: [], items: [], natures: [], types: [], ...p, format: p.format || {}, bySpecies, byItem };
        pools.set(format, v);
        if (!stop) setPool(v);
      })
      .catch((e) => !stop && setError(e.message));
    return () => { stop = true; };
  }, [format, attempt]);
  return { pool, error, retry: () => setAttempt((n) => n + 1) };
}

export async function getMovepool(format, species) {
  const k = `${format}|${species}`;
  if (!movepools.has(k)) {
    movepools.set(k, api("GET", `/api/movepool?format=${encodeURIComponent(format)}&species=${encodeURIComponent(species)}`)
      .then((r) => r.moves)
      .catch((e) => { movepools.delete(k); throw e; }));
  }
  return movepools.get(k);
}

export function useMovepool(format, species) {
  const [moves, setMoves] = useState(null);
  useEffect(() => {
    if (!format || !species) { setMoves(null); return; }
    let stop = false;
    getMovepool(format, species).then((m) => !stop && setMoves(m)).catch(() => !stop && setMoves([]));
    return () => { stop = true; };
  }, [format, species]);
  return moves;
}

/** Short format label: "[Gen 9 Champions] BSS Reg M-D" -> "Champions · BSS Reg M-D". */
export function formatLabel(name) {
  const m = /^\[Gen (\d+)( [^\]]+)?\] (.*)$/.exec(name || "");
  if (!m) return name;
  const tag = (m[2] || "").trim();
  return tag ? `${tag} · ${m[3]}` : `Gen ${m[1]} · ${m[3]}`;
}

export function emptyTeam(n = 6) {
  return Array.from({ length: n }, () => null);
}
