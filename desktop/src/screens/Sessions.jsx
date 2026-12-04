import { useEffect, useState } from "react";
import { ClipboardCopy, Play, ShieldCheck, Square, Timer } from "lucide-react";
import { api } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { Button, Card, Field, Notice, Select } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { BUDGETS, Heatmap, Interval, ReportFrame, TaskLog, pct, useApi } from "../components/lab.jsx";

const KIND = { optimize: "Optimize", build: "Build", novel: "Explore", humanize: "Humanlike check",
  confirm: "Confirmation", ablate: "Ablation", collect: "Plan data" };

export default function Sessions() {
  const { params, running } = useApp();
  const list = useApi("/api/sessions", [running.length], { every: 15000 });
  const [id, setId] = useState(params.id || null);
  useEffect(() => { if (params.id) setId(params.id); }, [params.id]);
  useEffect(() => { if (!id && list.data?.length) setId(list.data[0].session_id); }, [list.data, id]);
  return (
    <div className="page page--wide">
      <div className="page-grid page-grid--split">
        <Card title="Sessions" sub="Newest first">
          {(list.data || []).map((s) => (
            <button key={s.session_id} type="button" className="list-btn" aria-current={s.session_id === id} onClick={() => setId(s.session_id)}>
              <div>{KIND[s.mode] || s.mode} <span className="muted small">· {s.status}</span></div>
              <div className="mono small muted">{s.name || s.session_id} · {s.n} battles</div>
            </button>
          ))}
          {list.data?.length === 0 && <p className="muted">Nothing yet. Start a session from Train.</p>}
        </Card>
        {id ? <SessionDetail id={id} /> : <Card><p className="muted">Pick a session.</p></Card>}
      </div>
    </div>
  );
}

function SessionDetail({ id }) {
  const { startTask, tasks, toast, stopTask } = useApp();
  const live = Object.values(tasks).find((t) => (t.session === id || t.argv?.includes(id)) && ["running", "stopping"].includes(t.status));
  const { data: s, error } = useApi(`/api/sessions/${id}`, [id], { every: live ? 5000 : 0 });
  const [budget, setBudget] = useState("1h");
  if (error) return <Card><Notice tone="neg">{error}</Notice></Card>;
  if (!s) return <Card><p className="muted">Loading…</p></Card>;
  const r = s.row;
  const frac = r.budget_s ? Math.min(1, (r.used_s || 0) / r.budget_s) : r.budget_battles ? Math.min(1, s.battles / r.budget_battles) : null;
  const act = async (kind, extra = {}) => {
    try { await startTask(kind, { session: id, budget, ...extra }); toast("Started; follow it here or in Activity", "positive"); }
    catch (e) { toast(e.message, "negative", 9000); }
  };
  const copyTeam = async (key) => {
    const { export: text } = await api("GET", `/api/sessions/${id}/candidates/${key}`);
    await navigator.clipboard.writeText(text);
    toast("Team copied in Showdown format", "positive");
  };
  const humanize = r.mode === "humanize";
  return (
    <div className="stack">
      <PageHeader aside={`${KIND[r.mode] || r.mode} · ${r.status}`} />
      <Card title={r.name || id} sub={`${r.format} · ${s.battles} battles · ${Math.round((r.used_s || 0) / 60)} of ${r.budget_s ? Math.round(r.budget_s / 60) + " min" : r.budget_battles ? r.budget_battles + " battles" : "∞"}${s.rate.per_min ? ` · ${s.rate.per_min} battles/min` : ""}`}
        actions={<div className="actions">
          {live ? <Button icon={Square} onClick={() => stopTask(live.id)}>Stop</Button> : (
            <>
              <Select aria-label="More time" value={budget} onChange={(e) => setBudget(e.target.value)} options={BUDGETS} />
              {r.status !== "done" && <Button icon={Play} onClick={() => act("resume")}>Resume</Button>}
              {r.mode === "optimize" && <Button icon={ShieldCheck} onClick={() => act("confirm")}>Confirm on hold-out</Button>}
              {["optimize", "build", "novel"].includes(r.mode) && <Button icon={ShieldCheck} onClick={() => act("humanize")}>Humanlike check</Button>}
            </>
          )}
        </div>}>
        {frac != null && <div className="bar-track" aria-label="Budget used"><div className="bar-fill" style={{ width: `${frac * 100}%` }} /></div>}
      </Card>

      {s.leaders.length > 0 && (
        <Card title={humanize ? "Humanlike vs ceiling" : r.mode === "optimize" ? "Your team now vs the original" : "Best teams so far"}
          sub={humanize ? `Same opponents for both pilots: ${s.state.humanlike} (humanlike) and ${s.state.ceiling} (ceiling). Gap = ceiling − humanlike; small = forgiving.`
            : s.leaders.some((l) => l.fresh) ? "Win rates from fresh final battles only." : "While the search runs these are selection-biased; the final tier re-measures them on fresh battles."}>
          <div className="table-wrap"><table className="table">
            <thead>{humanize
              ? <tr><th>Team</th><th>Humanlike</th><th>Ceiling</th><th>Gap</th><th>Verdict</th></tr>
              : <tr><th>Team</th><th>Win rate [95% interval]</th><th /></tr>}</thead>
            <tbody>{s.leaders.map((l) => humanize ? (
              <tr key={l.key}><td>{l.label}</td>
                <td><Interval est={[l.humanize.human.wr, l.humanize.human.lo, l.humanize.human.hi, l.humanize.human.n]} /></td>
                <td><Interval est={[l.humanize.ceiling.wr, l.humanize.ceiling.lo, l.humanize.ceiling.hi, l.humanize.ceiling.n]} /></td>
                <td className="num">{l.humanize.gap.pairs >= 10 ? `${(l.humanize.gap.mean * 100).toFixed(1)} [${(l.humanize.gap.lo * 100).toFixed(0)}, ${(l.humanize.gap.hi * 100).toFixed(0)}]` : `${l.humanize.gap.pairs} draws`}</td>
                <td>{l.humanize.verdict}</td></tr>
            ) : (
              <tr key={l.key}><td>{l.label} <span className="mono small muted">{l.key}</span></td>
                <td><Interval est={l.estimate} /></td>
                <td><Button variant="ghost" icon={ClipboardCopy} onClick={() => copyTeam(l.key)}>Copy team</Button></td></tr>
            ))}</tbody>
          </table></div>
        </Card>
      )}

      {s.more_time.length > 0 && (
        <Card title="What more time buys" sub="How much the leader's 95% interval would narrow at the current pace (it shrinks with the square root of battles).">
          <div className="table-wrap"><table className="table">
            <thead><tr><th>More time</th><th className="num">Battles</th><th className="num">± now</th><th className="num">± then</th></tr></thead>
            <tbody>{s.more_time.map((m) => (
              <tr key={m.minutes}><td><Timer size={13} /> {m.minutes} min</td><td className="num">{m.battles}</td>
                <td className="num">{m.halfwidth_now} pts</td><td className="num">{m.halfwidth_then} pts</td></tr>))}</tbody>
          </table></div>
        </Card>
      )}

      <Card title="Where battles were spent" sub="Rows: teams tested (most battles first). Columns: opponent teams.">
        <Heatmap hm={s.heatmap} />
      </Card>
      {live && <Card title="Live output"><TaskLog task={live} /></Card>}
      {humanize && r.status !== "running" && <HumanizeReport id={id} />}
      <Card title="Full status"><pre className="pre-block">{s.status_text}</pre></Card>
    </div>
  );
}

function HumanizeReport({ id }) {
  const { data } = useApi("/api/reports");
  const rep = (data || []).find((r) => r.name === `${id}.html`);
  return rep ? <Card title="Report"><ReportFrame path={rep.path} height={560} /></Card> : null;
}
export { pct };
