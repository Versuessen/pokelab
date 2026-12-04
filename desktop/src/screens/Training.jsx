import { useEffect, useMemo, useState } from "react";
import { BookMarked, ChevronDown, ClipboardCopy, Map, Pause, Play, RotateCcw } from "lucide-react";
import { api } from "../lib/api.js";
import { emptyTeam, formatLabel } from "../lib/dex.js";
import { useApp } from "../state/store.jsx";
import { MonCard, PokeIcon, setDiff } from "../components/poke.jsx";
import { Interval, pct, ReportFrame, TaskLog } from "../components/lab.jsx";
import { Button, Card, ICON, Notice, Spinner } from "../components/ui.jsx";
import { changedCount, TrainingSettings, useSettingDefs } from "../components/TrainingSettings.jsx";

function dur(s) {
  if (!s) return "0 min";
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h} h ${m} min` : `${m} min`;
}

export default function Training() {
  const { params, tasks, setScreen } = useApp();
  const task = params.task ? tasks[params.task] : null;
  const id = params.id || task?.session;
  if (!id) {
    const failed = task && !["running", "stopping"].includes(task.status);
    return (
      <div className="page">
        <Card title="Preparing the training">
          {failed ? <Notice tone="neg">The training could not start. {task.lines?.slice(-3).map((l) => l[1]).join(" ")}</Notice> : (
            <div className="prep">
              <Spinner />
              <div>
                <p>PokeLab is reading how this format is played, completing your team and choosing opponents.</p>
                <p className="muted small">The first training of a format reads recent public replays first (about a minute).</p>
              </div>
            </div>
          )}
          {task && <details style={{ marginTop: 12 }}><summary className="muted small">Details</summary><TaskLog task={task} height={200} /></details>}
          {failed && <Button style={{ marginTop: 12 }} onClick={() => setScreen("home")}>Back</Button>}
        </Card>
      </div>
    );
  }
  return <TrainingView id={id} />;
}

function TrainingView({ id }) {
  const { tasks, startTask, stopTask, setScreen, setDraft, toast, draft } = useApp();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const live = Object.values(tasks).find((t) => (t.session === id || t.argv?.includes(id)) && ["running", "stopping"].includes(t.status));
  const running = !!live || d?.session?.status === "running";

  useEffect(() => {
    let stop = false, timer;
    const load = async () => {
      try { const x = await api("GET", `/api/trainings/${id}`); if (!stop) { setD(x); setErr(null); } }
      catch (e) { if (!stop) setErr(e.message); }
      if (!stop) timer = setTimeout(load, running ? 3000 : 15000);
    };
    load();
    return () => { stop = true; clearTimeout(timer); };
  }, [id, running]);

  if (err && !d) return <div className="page"><Notice tone="neg">{err}</Notice></div>;
  if (!d) return <div className="page"><Spinner /></div>;

  const status = d.session.status;
  const done = d.phase === "finished";
  const p = d.progress;
  const res = d.result;
  const best = d.best;
  const locks = d.locks || {};
  const statsBy = Object.fromEntries((best.stats || []).filter(Boolean).map((s) => [s.species, s]));
  const startBy = Object.fromEntries((d.start_sets || []).map((s) => [s.species, s]));

  const copy = async () => {
    const r = await api("GET", `/api/trainings/${id}/export`);
    await navigator.clipboard.writeText(r.export);
    toast("Team copied in Showdown's format: paste it into Showdown's teambuilder (Import from text)", "positive", 7000);
  };
  const save = async () => {
    await api("PUT", "/api/myteams", { name: `${formatLabel(d.format_name)} (trained)`, format: d.session.format, sets: best.sets });
    toast("Saved to My teams", "positive");
  };
  const again = () => {
    setDraft({ ...(draft || {}), format: d.session.format, team: best.sets.concat(emptyTeam()).slice(0, 6), locks: {}, opponents: { kind: "meta", keys: [] }, time: "done" });
    setScreen("home");
  };
  const resume = async () => {
    try { await startTask("resume", { session: id, budget: "4h" }); } catch (e) { toast(e.message, "negative"); }
  };

  return (
    <div className="page training">
      <div className="training__head">
        <div>
          <div className="training__fmt">{formatLabel(d.format_name)}</div>
          <div className="muted small">Started {new Date(d.session.created_at).toLocaleString()} · {d.battles.toLocaleString()} battles · {dur(d.session.used_s)}</div>
        </div>
        <div className="actions">
          {running && live && <Button icon={Pause} onClick={() => stopTask(live.id)}>{live.status === "stopping" ? "Stopping…" : "Pause"}</Button>}
          {!running && !done && <Button variant="primary" icon={Play} onClick={resume}>Continue training</Button>}
          {done && <Button icon={ClipboardCopy} onClick={copy}>Copy for Showdown</Button>}
          {done && <Button icon={BookMarked} onClick={save}>Save to My teams</Button>}
          {done && <Button variant="ghost" icon={RotateCcw} onClick={again}>Train again from this team</Button>}
        </div>
      </div>

      {!done && (
        <Card title={p.stage}>
          <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(p.fraction * 100)}>
            <span style={{ width: `${Math.max(2, p.fraction * 100)}%` }} />
          </div>
          <div className="progress__meta muted small">
            <span>{running ? (d.rate?.per_min ? `${Math.round(d.rate.per_min)} battles per minute` : "Starting battles…") : status === "stale" ? "Interrupted (the app or computer was closed). Continue where it stopped." : "Paused."}</span>
            <span>{d.tested} changes tested · {d.accepted.length} kept</span>
          </div>
          <p className="muted small" style={{ marginTop: 8 }}>
            PokeLab changes one thing at a time (a Pokémon, a move, an item, an ability, a nature, a spread), plays both versions against the same opponents, and keeps a change only when it clearly wins more.
            When nothing improves any more, it rebuilds the team a different way to check that it is not stuck, and keeps whichever is better.
          </p>
        </Card>
      )}

      {done && res && <ResultCard d={d} />}

      <Card title={done ? "Your best team" : "Best team so far"}
        actions={!done && best.estimate ? <span className="small">Wins <Interval est={best.estimate} label="during training" /> <span className="muted">(during training)</span></span> : null}>
        <div className="monGrid">
          {best.sets.map((s, i) => (
            <MonCard key={i} set={s} stats={statsBy[s.species]} compact={!done}
              locked={Object.entries(locks).some(([k, v]) => v && (d.start_sets[k]?.species === s.species))}
              changed={setDiff(startBy[s.species], s)} />
          ))}
        </div>
        {d.start_sets.length > 0 && <Changes start={d.start_sets} best={best.sets} accepted={d.accepted} done={done} />}
      </Card>

      <SettingsCard id={id} d={d} running={running} done={done} />

      {done && <HowToPlay id={id} format={d.session.format} />}

      <Advanced d={d} live={live} />
    </div>
  );
}

function SettingsCard({ id, d, running, done }) {
  const { toast } = useApp();
  const defs = useSettingDefs();
  const [levels, setLevels] = useState(d.settings);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setLevels(d.settings); }, [JSON.stringify(d.settings)]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify(levels) !== JSON.stringify(d.settings);
  const apply = async (cont) => {
    setBusy(true);
    try {
      const r = await api("POST", `/api/trainings/${id}/settings`, { levels, continue: cont });
      toast(r.applied === "restarting" ? "Applying: the training pauses after its current battles and continues with the new settings."
        : r.applied === "continuing" ? "Training continues from the best team with these settings." : "Settings saved: they apply when you continue the training.", "positive", 7000);
    } catch (e) { toast(e.message, "negative"); }
    finally { setBusy(false); }
  };
  return (
    <Card title="Training settings" sub={done
      ? "Not happy with the team? Change what counts as a good result or how the training searches, then continue from the best team."
      : "Changes apply to the rest of this training."}>
      <TrainingSettings levels={levels} onChange={setLevels} />
      <div className="actions" style={{ marginTop: 12 }}>
        {done && <Button variant="primary" icon={Play} disabled={busy} onClick={() => apply(true)}>Continue training with these settings</Button>}
        {!done && running && <Button variant="primary" disabled={busy || !dirty} onClick={() => apply(false)}>Apply now</Button>}
        {!done && !running && <Button disabled={busy || !dirty} onClick={() => apply(false)}>Save settings</Button>}
        {defs && !done && <span className="muted small">{changedCount(defs, d.settings)} changed from the defaults in this training</span>}
      </div>
    </Card>
  );
}

function ResultCard({ d }) {
  const r = d.result;
  const e = r.champion_estimate;
  const yours = r.input_estimate;
  return (
    <Card title="Result" className="result">
      {e ? (
        <div className="result__big">
          <div className="result__wr num">{pct(e[0])}</div>
          <div>
            <div>wins against {r.holdout_teams} opponent teams {d.field?.source === "chosen by you" ? "you chose" : "it never trained against"}</div>
            <div className="muted small">95% interval {pct(e[1], 0)}–{pct(e[2], 0)} from {e[3]} fresh battles</div>
          </div>
        </div>
      ) : <p>No final measurement.</p>}
      {yours && (
        <p>Your own team in the same battles: <b>{pct(yours[0])}</b> <span className="muted small">({pct(yours[1], 0)}–{pct(yours[2], 0)})</span>.
          {e && e[1] > yours[2] ? " The trained team is clearly better." : e && yours[1] > e[2] ? " Your original was better against these opponents." : " The intervals overlap: the difference may be smaller than it looks."}</p>
      )}
      <p className="muted small">
        {r.stopped_by_time
          ? "Training stopped at the time limit, so more time may still find improvements. "
          : `Training stopped by itself: from this team, no change it tested won ${Math.round(r.effect * 100)} or more points more often, and ${r.routes_without_gain} rebuilt team${r.routes_without_gain === 1 ? "" : "s"} in a row ended worse. `}
        It tested {r.tested_changes} versions and kept {r.accepted_changes} changes. This is the best team it found, not a proof that no better team exists.
      </p>
    </Card>
  );
}

function Changes({ start, best, accepted, done }) {
  const lines = useMemo(() => {
    const out = [];
    const bs = new Set(best.map((s) => s.species));
    const ss = new Set(start.map((s) => s.species));
    for (const s of start) if (!bs.has(s.species)) out.push(`${s.species} was replaced`);
    for (const s of best) if (!ss.has(s.species)) out.push(`${s.species} joined the team`);
    return out;
  }, [start, best]);
  if (!accepted.length && !lines.length) {
    return <p className="muted small" style={{ marginTop: 10 }}>{done ? "None of the tested changes beat the team PokeLab started from." : "No change has beaten the starting team yet."}</p>;
  }
  return (
    <details className="changes" open={accepted.length <= 8}>
      <summary>What training changed ({accepted.length})</summary>
      <ul>
        {accepted.map((a, i) => <li key={i}>{a.change.replace(/\s*\(\d+%\)$/, "")}</li>)}
      </ul>
      {lines.length > 0 && <p className="muted small">{lines.join(" · ")}</p>}
    </details>
  );
}

function HowToPlay({ id, format }) {
  const { startTask, tasks } = useApp();
  const [taskId, setTaskId] = useState(null);
  const [path, setPath] = useState(null);
  const t = taskId ? tasks[taskId] : null;
  useEffect(() => {
    if (t && t.status === "done") {
      const html = (t.outputs || []).find((o) => o.endsWith(".html") && !o.includes("cheat"));
      if (html) setPath(html);
    }
  }, [t]);
  const build = async () => {
    const r = await api("GET", `/api/trainings/${id}/export`);
    const saved = await api("PUT", "/api/team", { path: `teams/trained/${id}.txt`, text: r.export });
    const tk = await startTask("plan", { team: saved.saved, format });
    setTaskId(tk.id);
  };
  return (
    <Card title="How to play it">
      {path ? <ReportFrame path={path} height={720} title="Game plan" /> : t && t.status === "running" ? (
        <div className="prep"><Spinner /><span>Writing the game plan from the training's battles…</span></div>
      ) : (
        <>
          <p className="muted">A game plan from the battles this team played: which Pokémon to lead with against common teams, how to answer the main threats, and rules that held up in the data.</p>
          <Button icon={Map} onClick={build}>Create the game plan</Button>
          {t && t.status !== "running" && !path && <Notice tone="warn">The game plan could not be built: {t.lines?.slice(-2).map((l) => l[1]).join(" ")}</Notice>}
        </>
      )}
    </Card>
  );
}

function Advanced({ d, live }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="advanced">
      <button type="button" className="advanced__toggle" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <ChevronDown {...ICON} className={open ? "rot" : ""} aria-hidden="true" /> Advanced: what was tested and why
      </button>
      {open && (
        <div className="advanced__body">
          <dl className="kv small">
            <dt>Knowledge of the format</dt><dd>{d.field?.knowledge || "–"}</dd>
            <dt>Opponents</dt><dd>{d.field ? `${d.field.teams} teams (${d.field.source}); ${d.field.holdout} kept aside for the final check` : "–"}</dd>
            <dt>Routes</dt><dd>{(d.routes || []).length ? d.routes.map((r) => `route ${r.route + 1}: ${r.sweeps} sweep(s)${r.estimate ? `, ${pct(r.estimate[0])}` : ""}`).join(" · ") : "first route running"}</dd>
          </dl>
          <ol className="timeline">
            {d.events.map((e) => <Event key={e.id} e={e} />)}
          </ol>
          {live && <TaskLog task={live} height={240} />}
        </div>
      )}
    </div>
  );
}

function Event({ e }) {
  const t = new Date(e.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  let text, tone = "";
  switch (e.kind) {
    case "accept": tone = "pos"; text = <>Kept: <b>{e.change}</b> ({e.cand_only_wins} vs {e.inc_only_wins} wins where results differed, {e.pairs} paired battles)</>; break;
    case "reject": tone = "neg"; text = <>Rejected: {e.change} ({e.cand_only_wins} vs {e.inc_only_wins} in {e.pairs} paired battles: {String(e.decision).replace(/_/g, " ")})</>; break;
    case "challenge": text = <>Testing head-to-head: {e.change || "best candidate"}</>; break;
    case "pruned": text = <>Slot {(e.slot ?? 0) + 1}: none of the tested changes looked better</>; break;
    case "slot": text = <>{e.species}: {e.neighbours} versions to test ({e.species_swaps} other Pokémon, {e.explore} off-meta options)</>; break;
    case "route_end": text = <>Route {(e.route ?? 0) + 1} reached its best version {e.estimate ? `(${pct(e.estimate[0])} during training)` : ""}</>; break;
    case "route_duel": tone = e.decision === "accept" ? "pos" : ""; text = <>Route {(e.route ?? 0) + 1} vs best team: {e.challenger_only_wins} vs {e.champion_only_wins} → {e.decision === "accept" ? "new best team" : "kept the best team"}</>; break;
    case "result": tone = "pos"; text = <>Final check finished</>; break;
    case "created": text = <>Training started</>; break;
    default: text = e.kind;
  }
  return (
    <li className={`timeline__item${tone ? ` timeline__item--${tone}` : ""}`}>
      <span className="timeline__t muted num">{t}</span>
      {e.species && <PokeIcon species={e.species} />}
      <span>{text}</span>
    </li>
  );
}
