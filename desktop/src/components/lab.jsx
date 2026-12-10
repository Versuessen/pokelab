import { useCallback, useEffect, useRef, useState } from "react";
import { Square } from "lucide-react";
import { api, apiText } from "../lib/api.js";
import { printHtml } from "./Export.jsx";
import { LIVE, useApp } from "../state/store.jsx";
import { Button, ICON, Select } from "./ui.jsx";

/** Load data from the backend; `reload` re-fetches. Re-runs when deps change. */
export function useApi(path, deps = [], { every } = {}) {
  const { ready } = useApp();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);
  const reload = useCallback(async () => {
    if (!ready || !path) return;
    setLoading(true);
    try { setData(await api("GET", path)); setError(null); }
    catch (e) { setError(e.message); }
    finally { setLoading(false); }
  }, [ready, path]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { reload(); }, [reload, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!every) return;
    const iv = setInterval(reload, every);
    return () => clearInterval(iv);
  }, [every, reload]);
  return { data, error, loading, reload, setData };
}

export const pct = (x, d = 1) => (x == null || Number.isNaN(x) ? "–" : `${(x * 100).toFixed(d)}%`);

/** A win rate with its 95 % interval and n, drawn as a bar. est = [mean, lo, hi, n]. */
export function Interval({ est, label }) {
  if (!est) return <span className="muted">no data yet</span>;
  const [m, lo, hi, n] = est;
  return (
    <span className="interval" title={`${label ? label + ": " : ""}${pct(m)} (95% interval ${pct(lo)}–${pct(hi)}, n=${n})`}>
      <span className="interval__track" aria-hidden="true">
        <span className="interval__ci" style={{ left: `${lo * 100}%`, width: `${Math.max((hi - lo) * 100, 0.8)}%` }} />
        <span className="interval__mid" style={{ left: `${m * 100}%` }} />
        <span className="interval__half" />
      </span>
      <span className="num">{pct(m)}</span>
      <span className="muted num">[{(lo * 100).toFixed(0)}–{(hi * 100).toFixed(0)}] n={n}</span>
    </span>
  );
}

/** Where the battles went: candidates (rows) × opponents (columns). */
export function Heatmap({ hm }) {
  if (!hm || !hm.rows.length) return <p className="muted">No battles yet.</p>;
  const max = Math.max(1, ...hm.cells.flat());
  return (
    <div className="heatmap" role="table" aria-label="Battles per team and opponent">
      <div className="heatmap__grid" style={{ gridTemplateColumns: `120px repeat(${hm.cols.length}, minmax(10px, 1fr)) 56px` }}>
        <span />
        {hm.cols.map((c) => <span key={c} className="heatmap__col" title={c} />)}
        <span className="heatmap__h muted">total</span>
        {hm.rows.map((r, i) => (
          <Row key={r} name={r} cells={hm.cells[i]} max={max} cols={hm.cols} total={hm.row_totals[i]} />
        ))}
      </div>
      <p className="muted small">{hm.total} battles. Each column is one opponent team (hover for its name); darker = more battles.</p>
    </div>
  );
}
function Row({ name, cells, max, cols, total }) {
  return (
    <>
      <span className="heatmap__row mono" title={name}>{name}</span>
      {cells.map((v, j) => (
        <span key={j} className="heatmap__cell" title={`${name} vs ${cols[j]}: ${v} battles`}
          style={{ opacity: v ? 0.15 + 0.85 * (v / max) : 0.05 }} />
      ))}
      <span className="num small">{total}</span>
    </>
  );
}

/** Live output of a background task, with Stop. */
export function TaskLog({ task, height = 260 }) {
  const { stopTask } = useApp();
  const ref = useRef(null);
  useEffect(() => { if (ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [task?.lines?.length]);
  if (!task) return null;
  const live = LIVE.includes(task.status);
  return (
    <div className="tasklog">
      <div className="tasklog__bar">
        <span className={`chip${task.status === "failed" ? " chip--neg" : task.status === "done" ? " chip--pos" : ""}`}>{task.status}</span>
        <span className="mono small muted tasklog__cmd" title={task.argv?.join(" ")}>pokelab {task.argv?.join(" ")}</span>
        <span className="spacer" />
        {live && (
          <Button onClick={() => stopTask(task.id)} disabled={task.status === "stopping"}
            title="Stop the battles in progress and end this task (a training can be continued later)">
            <Square {...ICON} size={13} /> {task.status === "stopping" ? "Stopping…" : "Stop"}
          </Button>
        )}
      </div>
      <pre className="tasklog__pre" ref={ref} style={{ maxHeight: height }}>
        {(task.lines || []).map(([, l]) => l).join("\n") || "starting…"}
      </pre>
    </div>
  );
}

/** A generated HTML report, shown inside the app. */
export function ReportFrame({ path, height = 640, title, printable }) {
  const [html, setHtml] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    if (!path) return;
    const name = path.split(/[\\/]/).pop();
    apiText(`/files/reports/${encodeURIComponent(name)}`).then(setHtml).catch((e) => setErr(e.message));
  }, [path]);
  if (err) return <p className="muted">Could not load the report: {err}</p>;
  if (!html) return <p className="muted">Loading report…</p>;
  const frame = <iframe className="report-frame" title={title || "Report"} srcDoc={html} sandbox="allow-same-origin" style={{ height }} />;
  if (!printable) return frame;
  return (
    <div>
      <div className="actions" style={{ marginBottom: 8 }}>
        <Button onClick={() => printHtml(html)} title="Opens the print dialog: choose Save as PDF to keep it as a file">Save as PDF or print</Button>
      </div>
      {frame}
    </div>
  );
}

/** Team file picker fed by /api/teams. */
export function TeamSelect({ value, onChange, label = "Team" }) {
  const { data } = useApi("/api/teams");
  const opts = (data || []).map((t) => [t.path, `${t.name}${t.mine ? " (my team)" : ""} — ${t.folder}`]);
  return (
    <Select aria-label={label} value={value || ""} onChange={(e) => onChange(e.target.value)}
      options={[["", "My team (from Settings)"], ...opts]} />
  );
}

export const BUDGETS = [["15m", "15 min"], ["30m", "30 min"], ["1h", "1 hour"], ["2h", "2 hours"], ["4h", "4 hours"], ["8h", "8 hours"]];

/** Latest task of a kind (optionally for a session), for showing its output. */
export function useLatestTask(kind, session) {
  const { tasks } = useApp();
  return Object.values(tasks)
    .filter((t) => t.kind === kind && (!session || t.session === session || t.argv?.includes(session)))
    .sort((a, b) => b.started - a.started)[0] || null;
}
