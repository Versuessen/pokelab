import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { CircleCheck, CircleX, Info, PanelLeft, TriangleAlert, X } from "lucide-react";
import { useApp } from "../state/store.jsx";
import { NAV, NAV_EXPERT, NAV_LOWER, titleOf } from "../nav.js";
import { BrandMark, ICON } from "./ui.jsx";

export const RAIL_QUERY = "(max-width: 1100px)";
export function useNarrow(query = RAIL_QUERY) {
  const [m, setM] = useState(() => window.matchMedia?.(query).matches ?? false);
  useEffect(() => {
    const mq = window.matchMedia?.(query);
    if (!mq) return;
    const on = () => setM(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return m;
}

function NavList({ items, label, collapsed }) {
  const { screen, setScreen, running } = useApp();
  const meta = { running: running.length ? String(running.length) : null };
  return (
    <nav className="nav-section" aria-label={label}>
      <ul className="nav-list">
        {items.map((n) => {
          const Icon = n.icon;
          const active = screen === n.id || (n.id === "home" && screen === "training");
          const m = n.meta ? meta[n.meta] : null;
          return (
            <li key={n.id}>
              <button type="button" className="nav-item" aria-current={active ? "page" : undefined}
                title={collapsed ? n.label : undefined} aria-label={collapsed ? n.label : undefined} onClick={() => setScreen(n.id)}>
                <Icon {...ICON} aria-hidden="true" />
                <span className="nav-item__label">{n.label}</span>
                {m != null && <span className="nav-item__meta">{m}</span>}
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function Sidebar({ collapsed, narrow, onToggle }) {
  const { expert } = useApp();
  return (
    <aside className="sidebar" aria-label="Main navigation">
      <div className="sidebar__top">
        <div className="brand">
          <BrandMark />
          <span className="brand__name">PokéLab</span>
          <button type="button" className="btn btn--ghost btn--icon brand__toggle" onClick={onToggle}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-pressed={narrow ? undefined : collapsed}>
            <PanelLeft {...ICON} />
          </button>
        </div>
      </div>
      <div className="sidebar__divider" />
      <div className="sidebar__scroll">
        <NavList items={NAV} label="Screens" collapsed={collapsed} />
        <div className="sidebar__divider" />
        <div className="nav-heading">More</div>
        <NavList items={NAV_LOWER} label="More" collapsed={collapsed} />
        {expert && (<><div className="sidebar__divider" /><div className="nav-heading">Expert tools</div><NavList items={NAV_EXPERT} label="Expert tools" collapsed={collapsed} /></>)}
      </div>
    </aside>
  );
}

export function Topbar() {
  const { screen, backend, running, setScreen, setup } = useApp();
  const active = running.filter((t) => !["paused", "pausing"].includes(t.status));
  const busy = active.length > 0;
  const paused = !busy && running.length > 0;
  const ok = backend.phase === "running" && setup?.phase === "ready";
  const label = backend.phase === "failed" ? "Stopped" : !ok ? "Getting ready…" : busy ? "Training" : paused ? "Paused" : "Ready";
  return (
    <header className="topbar">
      <h1 className="topbar__title">{titleOf(screen)}</h1>
      <span id="page-context" className="topbar__slot" />
      <div className="topbar__actions">
        <button type="button" className={`status-pill${ok ? "" : " status-pill--warn"}`} onClick={() => (busy || paused) && setScreen("home")}
          title={ok ? "Everything runs on this computer" : backend.error || setup?.error || ""}>
          {busy ? <span className="spinner" aria-hidden="true" /> : <span className="dot" style={{ background: !ok ? "var(--warning)" : paused ? "var(--text-3)" : "var(--positive)" }} />}
          {label}
        </button>
      </div>
    </header>
  );
}

/** Short page context next to the title (portalled into the top bar). */
export function PageHeader({ aside }) {
  const [slot, setSlot] = useState(null);
  useEffect(() => setSlot(document.getElementById("page-context")), []);
  if (!slot || aside == null || aside === "") return null;
  return createPortal(<span className="topbar__context">{aside}</span>, slot);
}

const TOAST_ICON = { positive: CircleCheck, negative: CircleX, warning: TriangleAlert, neutral: Info };
export function Toasts() {
  const { toasts, dismissToast } = useApp();
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((t) => {
        const I = TOAST_ICON[t.tone] || Info;
        return (
          <div key={t.id} className={`toast toast--${t.tone}`}>
            <I {...ICON} className="toast__icon" aria-hidden="true" />
            <span className="toast__msg">{t.text}</span>
            <button type="button" className="btn btn--ghost btn--icon" aria-label="Dismiss" onClick={() => dismissToast(t.id)}>
              <X {...ICON} size={14} />
            </button>
          </div>
        );
      })}
    </div>
  );
}
