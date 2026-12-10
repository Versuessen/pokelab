/**
 * Discord status ("rich presence"): what you are doing in PokéLab, shown on
 * your Discord profile. Sent to the Discord app on this PC over its local pipe
 * (the Rust side); nothing goes over the network from PokéLab.
 *
 * Screens describe themselves with `useDiscord(hint)`; <DiscordPresence/>
 * turns the current screen and hint into a status and, during a training,
 * rotates the second line every 15 s (Discord's own refresh rate).
 */
import { useEffect, useRef, useState } from "react";
import { inTauri, invoke } from "./api.js";

const KEY_ON = "pokelab.discord";
const KEY_PRIVACY = "pokelab.discordPrivacy";
export const ROTATE_MS = 15000;
const SPRITE = (id) => `https://play.pokemonshowdown.com/sprites/dex/${id}.png`;
const LOGO = "pokelab";                    // art asset uploaded to the Discord application

// ------------------------------------------------------------------ settings
const settingListeners = new Set();
export function discordSettings() {
  let on = true, privacy = "team";
  try {
    on = localStorage.getItem(KEY_ON) !== "0";
    privacy = localStorage.getItem(KEY_PRIVACY) === "format" ? "format" : "team";
  } catch { /* defaults */ }
  return { on, privacy };
}
export function setDiscordSettings(patch) {
  const cur = { ...discordSettings(), ...patch };
  try {
    localStorage.setItem(KEY_ON, cur.on ? "1" : "0");
    localStorage.setItem(KEY_PRIVACY, cur.privacy);
  } catch { /* */ }
  settingListeners.forEach((f) => f(cur));
}
export function useDiscordSettings() {
  const [s, setS] = useState(discordSettings);
  useEffect(() => { settingListeners.add(setS); return () => settingListeners.delete(setS); }, []);
  return [s, setDiscordSettings];
}

// ------------------------------------------------------------------ hints from screens
// A stack: a dialog's hint (editing a slot) covers its screen's hint and
// uncovers it again when the dialog closes.
const stack = [];
let seq = 0;
const hintListeners = new Set();
const top = () => (stack.length ? stack[stack.length - 1].h : null);
function changed() { const h = top(); hintListeners.forEach((f) => f(h)); }

/** A screen says what it shows: {kind, ...}. Removed when the screen goes away. */
export function useDiscord(hint) {
  const key = hint ? JSON.stringify(hint) : "";
  const id = useRef(null);
  if (id.current == null) id.current = ++seq;
  useEffect(() => {
    if (!key) return undefined;
    const me = id.current, h = JSON.parse(key);
    const i = stack.findIndex((e) => e.id === me);
    if (i >= 0) stack[i].h = h; else stack.push({ id: me, h });
    changed();
    return () => {
      const j = stack.findIndex((e) => e.id === me);
      if (j >= 0) stack.splice(j, 1);
      changed();
    };
  }, [key]);
}

function useHint() {
  const [h, setH] = useState(top);
  useEffect(() => { hintListeners.add(setH); return () => hintListeners.delete(setH); }, []);
  return h;
}

// ------------------------------------------------------------------ building the status
const pct = (x) => `${Math.round(x * 100)}%`;
const num = (n) => Number(n || 0).toLocaleString("en-US");

/** The rotating second lines of a running training, in the order they cycle. */
export function trainingLines(t, privacy) {
  const lines = [`Battle ${num(t.battles)}`];
  const est = t.estimate;
  if (est && t.battles >= 50) lines.push(`Winning ${pct(est)} of games`);
  const showTeam = privacy !== "format";
  if (t.phase === "bring") lines.push("Deciding who leads");
  else if (t.phase === "final") lines.push("Final check vs fresh teams");
  else if (t.route > 0) lines.push("Testing a bold new route");
  else if (showTeam && t.tuning) lines.push(`Polishing ${t.tuning}'s set`);
  if (t.opponents) lines.push(`Up against ${t.opponents} meta teams`);
  if (showTeam && t.struggling) lines.push(`Struggling vs ${t.struggling}`);
  if (showTeam && t.mvp) lines.push(`MVP so far: ${t.mvp}`);
  return lines;
}

const SCREEN_TEXT = {
  training: "Checking on a training",
  home: "Planning a training",
  teams: "Organizing teams",
  library: "Browsing teams",
  review: "Reviewing replays",
  help: "Reading the guide",
  settings: "Adjusting settings",
  plan: "Studying a game plan",
  xtrain: "Running an expert training",
  sessions: "Looking through trainings",
  activity: "Watching the lab work",
  setup: "Checking components",
  team: "Reading team files",
};

/**
 * {details, lines[], large_image, large_text, small_image, small_text, start}
 * for one moment. `lines` has one entry, or several that rotate.
 */
export function buildStatus({ screen, hint, privacy, appStart, ready }) {
  const base = { large_image: LOGO, large_text: "PokéLab", start: appStart };
  if (!ready) return { ...base, details: "Setting up PokéLab", lines: [] };
  const h = hint || {};
  const fmt = h.format_name;
  const named = (name, sprite) => (privacy !== "format" && name ? { name, sprite } : null);

  if (h.kind === "preparing") {
    return { ...base, details: "Preparing a training", small_image: "training", small_text: "Getting ready",
      lines: [h.replays ? `Reading replays ${num(h.replays[0])} of ${num(h.replays[1])}` : (h.stage || "Getting ready")],
      large_text: fmt || "PokéLab" };
  }
  if (h.kind === "training" && h.status === "loading") {
    return { ...base, details: "Checking on a training", lines: [] };
  }
  if (h.kind === "training") {
    const team = named(h.team_name, h.sprite);
    const label = team ? team.name : (fmt || "a team");
    const img = team?.sprite ? SPRITE(team.sprite) : LOGO;
    const largeText = [privacy !== "format" ? h.archetype : null, fmt, `${num(h.battles)} battles`, h.estimate != null && h.battles >= 50 ? `${pct(h.estimate)} wins` : null]
      .filter(Boolean).join(" · ");
    if (h.status === "running") {
      return { details: team ? `Training ${label}` : `Training · ${label}`, lines: trainingLines(h, privacy),
        large_image: img, large_text: largeText, small_image: "training", small_text: h.stage || "Training",
        start: h.start };
    }
    if (h.phase === "finished") {
      return { details: team ? `Trained ${label}` : `Trained a team · ${label}`,
        lines: [h.final != null ? `Wins ${pct(h.final)} vs unseen teams` : `${num(h.battles)} battles played`],
        large_image: img, large_text: largeText, small_image: "done", small_text: "Finished", start: appStart };
    }
    if (h.status === "failed") {
      return { ...base, details: "Training stopped", lines: [], small_image: "stopped", small_text: "Stopped" };
    }
    return { details: team ? `Paused: ${label}` : `Paused · ${label}`,
      lines: [[`Battle ${num(h.battles)}`, h.estimate != null && h.battles >= 50 ? `${pct(h.estimate)} wins` : null].filter(Boolean).join(" · ")],
      large_image: img, large_text: largeText, small_image: "paused", small_text: "Paused", start: appStart };
  }
  if (h.kind === "edit") {
    return { ...base, details: privacy !== "format" && h.species ? `Tuning ${h.species}` : "Building a team",
      lines: fmt ? [fmt] : [] };
  }
  if (h.kind === "build") return { ...base, details: "Building a team", lines: fmt ? [fmt] : [] };
  if (h.kind === "meta") {
    return { ...base, details: "Studying the meta", large_text: fmt || "PokéLab",
      lines: h.rising && privacy !== "format" ? [`Rising: ${h.rising}`] : (fmt ? [fmt] : []) };
  }
  if (h.kind === "library") return { ...base, details: "Browsing teams", large_text: fmt || "PokéLab", lines: fmt ? [fmt] : [] };
  if (h.kind === "repair") return { ...base, details: "Updating teams for new rules", lines: [] };
  return { ...base, details: SCREEN_TEXT[screen] || "Using PokéLab", lines: fmt ? [fmt] : [] };
}

// ------------------------------------------------------------------ the driver
export function DiscordPresence({ screen, ready }) {
  const hint = useHint();
  const [{ on, privacy }] = useDiscordSettings();
  const [tick, setTick] = useState(0);
  const appStart = useRef(Date.now()).current;
  const [available, setAvailable] = useState(false);

  useEffect(() => {
    if (!inTauri) return;
    invoke("discord_available").then((x) => setAvailable(!!x)).catch(() => setAvailable(false));
  }, []);
  useEffect(() => {
    const t = setInterval(() => setTick((n) => n + 1), ROTATE_MS);
    return () => clearInterval(t);
  }, []);

  const st = on && available ? buildStatus({ screen, hint, privacy, appStart, ready }) : null;
  const line = st && st.lines.length ? st.lines[tick % st.lines.length] : null;
  const payload = st ? {
    details: st.details, state: line, large_image: st.large_image, large_text: st.large_text,
    small_image: st.small_image || null, small_text: st.small_text || null, start: st.start || null,
  } : null;
  const key = JSON.stringify(payload);
  useEffect(() => {
    if (!inTauri || !available) return;
    invoke("discord_presence", { status: JSON.parse(key) }).catch(() => { /* Discord not running */ });
  }, [key, available]);
  return null;
}
