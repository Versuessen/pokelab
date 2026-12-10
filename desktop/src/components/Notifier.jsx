/**
 * A system notification when a training finishes or stops with an error, so a
 * long training can run while you do something else. Off in Settings.
 */
import { useEffect, useRef } from "react";
import { api, inTauri } from "../lib/api.js";
import { LIVE, useApp } from "../state/store.jsx";

async function notify(title, body) {
  try {
    if (inTauri) {
      const n = await import("@tauri-apps/plugin-notification");
      let ok = await n.isPermissionGranted();
      if (!ok) ok = (await n.requestPermission()) === "granted";
      if (ok) n.sendNotification({ title, body });
    } else if (typeof Notification !== "undefined") {
      if (Notification.permission === "default") await Notification.requestPermission();
      if (Notification.permission === "granted") new Notification(title, { body });
    }
  } catch { /* notifications are a convenience */ }
}

export function Notifier() {
  const { tasks } = useApp();
  const seen = useRef({});
  useEffect(() => {
    for (const t of Object.values(tasks)) {
      const was = seen.current[t.id];
      seen.current[t.id] = t.status;
      if (!was || !LIVE.includes(was) || LIVE.includes(t.status)) continue;
      if (!["auto", "resume"].includes(t.kind) || !["done", "failed"].includes(t.status)) continue;
      (async () => {
        let s = null;
        try { s = await api("GET", "/api/app-settings"); } catch { /* default on */ }
        if (s && s.notify === false) return;
        let name = "Your training", extra = "";
        if (t.session) {
          try {
            const d = await api("GET", `/api/trainings/${t.session}`);
            name = d.team_name?.name || d.format_name || name;
            const fin = d.result?.champion_estimate;
            if (d.phase === "finished" && fin) extra = ` It wins ${Math.round(fin[0] * 100)}% against teams it never trained against.`;
            else if (t.status === "done") extra = " It paused at its time limit; Continue training gives it more time.";
          } catch { /* keep the plain text */ }
        }
        if (t.status === "failed") notify("Training stopped by an error", `${name}: open PokéLab to see what happened and continue.`);
        else notify("Training finished", `${name}.${extra}`);
      })();
    }
  }, [tasks]);
  return null;
}
