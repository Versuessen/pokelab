// Talking to the local PokéLab backend.
//
// In the app every request goes through the Rust command `api_request`, which
// forwards it to the backend on 127.0.0.1 with the per-launch token. The
// webview itself never opens a network connection (strict CSP, no mixed
// content on Linux's tauri:// origin).
//
// Outside the app (vite dev in a browser) the page talks to a backend started
// by hand:  python pokelab.py api --port 8765 --token dev
// and is opened as  http://localhost:1420/?api=8765&token=dev

export const inTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
const qs = typeof location !== "undefined" ? new URLSearchParams(location.search) : new URLSearchParams();

export async function invoke(cmd, args) {
  const { invoke: inv } = await import("@tauri-apps/api/core");
  return inv(cmd, args);
}

export async function backendInfo() {
  if (inTauri) return invoke("backend_info");
  if (qs.get("api")) return { phase: "running", port: Number(qs.get("api")), log: [], version: "dev" };
  return { phase: "missing", log: ["Open with ?api=<port>&token=<token> outside the app."], version: "dev" };
}

export async function api(method, path, body) {
  if (inTauri) {
    const r = await invoke("api_request", { method, path, body: body === undefined ? null : JSON.stringify(body) });
    const data = r.body ? JSON.parse(r.body) : null;
    if (r.status >= 400) throw new Error(data?.error || `HTTP ${r.status}`);
    return data;
  }
  const res = await fetch(`http://127.0.0.1:${qs.get("api")}${path}`, {
    method,
    headers: { Authorization: `Bearer ${qs.get("token")}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.error || `HTTP ${res.status}`);
  return data;
}

/** Text body (reports, docs) through the same channel. */
export async function apiText(path) {
  if (inTauri) {
    const r = await invoke("api_request", { method: "GET", path, body: null });
    if (r.status >= 400) throw new Error(`HTTP ${r.status}`);
    return r.body;
  }
  const res = await fetch(`http://127.0.0.1:${qs.get("api")}${path}${path.includes("?") ? "&" : "?"}token=${qs.get("token")}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.text();
}

export async function openPath(path) {
  if (!inTauri) return window.open(`file://${path}`);
  const { openPath: op } = await import("@tauri-apps/plugin-opener");
  return op(path);
}

export async function openUrl(url) {
  if (!inTauri) return window.open(url, "_blank");
  const { openUrl: ou } = await import("@tauri-apps/plugin-opener");
  return ou(url);
}

export async function pickFile(filters) {
  if (!inTauri) return null;
  const { open } = await import("@tauri-apps/plugin-dialog");
  return open({ multiple: false, directory: false, filters });
}

export async function onBackendEvent(cb) {
  if (!inTauri) return () => {};
  const { listen } = await import("@tauri-apps/api/event");
  return listen("backend", (e) => cb(e.payload));
}
