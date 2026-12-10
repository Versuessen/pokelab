import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, backendInfo, onBackendEvent } from "../lib/api.js";
import { useTheme } from "../lib/theme.js";

/** Task states with a process behind them (a paused training waits warm). */
export const LIVE = ["queued", "running", "stopping", "pausing", "paused", "resuming"];

const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

/**
 * App state: the local backend (phase, port), its status, the tasks it runs
 * (with live output), the current screen and toasts. Screens fetch their own
 * data through `api`; this store only holds what several screens share.
 */
export function AppProvider({ children }) {
  const [backend, setBackend] = useState({ phase: "starting", log: [] });
  const [status, setStatus] = useState(null);
  const [screen, setScreenRaw] = useState(() => {
    const q = new URLSearchParams(location.search).get("screen");     // dev / screenshots
    if (q) return q;
    return "home";
  });
  const [params, setParams] = useState(() => {
    const q = new URLSearchParams(location.search);
    return q.get("id") ? { id: q.get("id") } : {};
  });
  const [tasks, setTasks] = useState({});
  const [toasts, setToasts] = useState([]);
  const [theme, setTheme] = useTheme();
  // The training being prepared (format, team, locks): kept across screens and restarts.
  const [draft, setDraftRaw] = useState(() => {
    try { return JSON.parse(localStorage.getItem("pokelab.draft")) || null; } catch { return null; }
  });
  const setDraft = useCallback((d) => {
    setDraftRaw((old) => {
      const v = typeof d === "function" ? d(old) : d;
      try { localStorage.setItem("pokelab.draft", JSON.stringify(v)); } catch { /* convenience only */ }
      return v;
    });
  }, []);
  const [expert, setExpertRaw] = useState(() => { try { return localStorage.getItem("pokelab.expert") === "1"; } catch { return false; } });
  const setExpert = useCallback((v) => { setExpertRaw(v); try { localStorage.setItem("pokelab.expert", v ? "1" : "0"); } catch { /* */ } }, []);
  const tasksRef = useRef(tasks);
  tasksRef.current = tasks;

  const setScreen = useCallback((id, p = {}) => {
    setScreenRaw(id);
    setParams(p);
    try { localStorage.setItem("pokelab.screen", id); } catch { /* convenience only */ }
  }, []);

  const toast = useCallback((text, tone = "neutral", ms = 5000) => {
    const id = Math.random().toString(36).slice(2);
    setToasts((t) => [...t, { id, text, tone }]);
    if (ms) setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), ms);
  }, []);
  const dismissToast = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), []);

  // ---- backend lifecycle ------------------------------------------------------
  useEffect(() => {
    let un = () => {};
    let alive = true;
    // Only re-render when something the window shows changed (not on every poll).
    const take = (b) => alive && b && setBackend((old) => {
      const same = old.phase === b.phase && old.port === b.port && old.error === b.error &&
        (old.log?.length || 0) === (b.log?.length || 0) && old.version === b.version;
      return same ? old : b;
    });
    const poll = () => backendInfo().then(take).catch(() => {});
    poll();
    onBackendEvent(take).then((f) => { un = f; }).catch(() => {});
    const iv = setInterval(poll, 3000);
    return () => { alive = false; un(); clearInterval(iv); };
  }, []);
  const engineUp = backend.phase === "running";
  // Zero setup: the backend installs what it needs on its own; we only watch.
  const [setup, setSetup] = useState(null);
  useEffect(() => {
    if (!engineUp) return;
    let stop = false, timer;
    const poll = async () => {
      try {
        const s = await api("GET", "/api/setup");
        if (stop) return;
        setSetup(s);
        if (s.phase !== "ready") timer = setTimeout(poll, s.phase === "failed" ? 5000 : 1200);
      } catch { if (!stop) timer = setTimeout(poll, 2000); }
    };
    poll();
    return () => { stop = true; clearTimeout(timer); };
  }, [engineUp]);
  const retrySetup = useCallback(async () => { setSetup(await api("POST", "/api/setup/retry")); }, []);
  const ready = engineUp;

  const refreshStatus = useCallback(async () => {
    try { setStatus(await api("GET", "/api/status")); } catch { /* backend not up yet */ }
  }, []);
  useEffect(() => { if (ready) refreshStatus(); }, [ready, refreshStatus]);

  // ---- tasks ------------------------------------------------------------------
  const startTask = useCallback(async (kind, params = {}) => {
    const t = await api("POST", "/api/tasks", { kind, params });
    setTasks((m) => ({ ...m, [t.id]: t }));
    return t;
  }, []);
  const stopTask = useCallback(async (id) => {
    setTasks((m) => (m[id] ? { ...m, [id]: { ...m[id], status: "stopping" } } : m));
    await api("POST", `/api/tasks/${id}/stop`);
  }, []);
  // Pause keeps the training's process warm; resume continues it in a second.
  const pauseTask = useCallback(async (id) => {
    setTasks((m) => (m[id] ? { ...m, [id]: { ...m[id], status: "pausing" } } : m));
    try { await api("POST", `/api/tasks/${id}/pause`); } catch { /* next poll shows the truth */ }
  }, []);
  const resumeTask = useCallback(async (id) => {
    setTasks((m) => (m[id] ? { ...m, [id]: { ...m[id], status: "resuming" } } : m));
    try { await api("POST", `/api/tasks/${id}/resume`); } catch { /* next poll shows the truth */ }
  }, []);

  useEffect(() => {
    if (!ready) return;
    let stop = false;
    const tick = async () => {
      // pick up tasks started elsewhere (another window, before a reload)
      try {
        const all = await api("GET", "/api/tasks");
        if (Array.isArray(all) && all.some((t) => !tasksRef.current[t.id])) {
          setTasks((m) => {
            const n = { ...m };
            for (const t of all) if (!n[t.id]) n[t.id] = { ...t, lines: [] };
            return n;
          });
        }
      } catch { /* ignore */ }
      for (const t of Object.values(tasksRef.current)) {
        if (!LIVE.includes(t.status) && t.fetched) continue;   // finished and read once
        try {
          const u = await api("GET", `/api/tasks/${t.id}?since=${t.seq_seen || 0}`);
          const unchanged = t.fetched && !(u.lines || []).length && u.status === t.status && u.session === t.session;
          if (unchanged) continue;
          setTasks((m) => {
            const old = m[t.id] || t;
            const lines = [...(old.lines || []), ...(u.lines || [])].slice(-3000);
            if (LIVE.includes(old.status) && !LIVE.includes(u.status)) {
              toast(`${u.title}: ${u.status === "done" ? "finished" : u.status}`,
                u.status === "done" ? "positive" : u.status === "stopped" ? "neutral" : "negative", 6000);
            }
            return { ...m, [t.id]: { ...old, ...u, lines, seq_seen: u.seq, fetched: true } };
          });
        } catch { /* backend restarting */ }
      }
      if (!stop) setTimeout(tick, 1500);
    };
    tick();
    return () => { stop = true; };
  }, [ready, toast]);

  const running = useMemo(() => Object.values(tasks).filter((t) => LIVE.includes(t.status)), [tasks]);

  const value = {
    backend, ready, status, refreshStatus, screen, setScreen, params, tasks, running,
    startTask, stopTask, pauseTask, resumeTask, toast, toasts, dismissToast, theme, setTheme,
    draft, setDraft, expert, setExpert, setup, retrySetup, engineUp,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
