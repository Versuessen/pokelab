import { useEffect, useMemo, useRef, useState } from "react";
import { BookMarked, ChevronDown, ClipboardCopy, Map, Pause, Play, RotateCcw } from "lucide-react";
import { api } from "../lib/api.js";
import { useDiscord } from "../lib/discord.js";
import { emptyTeam, formatLabel } from "../lib/dex.js";
import { LIVE, useApp } from "../state/store.jsx";
import { MonCard, PokeIcon, setDiff, TeamStrip } from "../components/poke.jsx";
import { Interval, pct, ReportFrame, TaskLog } from "../components/lab.jsx";
import { Button, Card, ICON, Notice, Segmented, Spinner, Stat, Tabs } from "../components/ui.jsx";
import { ExportPanel } from "../components/Export.jsx";
import { changedCount, TrainingSettings, useSettingDefs } from "../components/TrainingSettings.jsx";

/** The most telling line of a failed task's output (the exception, not the traceback). */
function lastError(task) {
  const lines = (task?.lines || []).map((l) => String(l[1] || "")).filter(Boolean);
  const exc = [...lines].reverse().find((l) => /^\w*(Error|Exception)\b/.test(l.trim()));
  return (exc || lines[lines.length - 1] || "unknown error").trim().slice(0, 240);
}

function when(v) {
  const t = new Date(v);
  return Number.isNaN(t.getTime()) ? "–" : t.toLocaleString();
}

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
    const failed = task && !LIVE.includes(task.status);
    return (
      <div className="page">
        <Card title="Preparing the training">
          {failed ? <Notice tone="neg">The training could not start. {task.lines?.slice(-3).map((l) => l[1]).join(" ")}</Notice> : (
            <Preparing task={task} starting={params.starting && !task} />
          )}
          {task && <details style={{ marginTop: 12 }}><summary className="muted small">Details</summary><TaskLog task={task} height={200} /></details>}
          {failed && <Button style={{ marginTop: 12 }} onClick={() => setScreen("home")}>Back</Button>}
        </Card>
      </div>
    );
  }
  return <TrainingView id={id} />;
}

/** Discord status for a training: a stable start time (active time so far, so
 *  Discord's "elapsed" matches the training clock) and the rotating details. */
const lastHint = {};          // per training: shown again at once when its screen reopens

function useTrainingPresence(id, d, running, crashed, tstate) {
  const startRef = useRef(null);
  const used = d?.session?.used_s || 0;
  const want = Date.now() - used * 1000;
  if (!running || ["paused", "pausing"].includes(tstate)) startRef.current = null;
  else if (startRef.current == null || Math.abs(startRef.current - want) > 90000) startRef.current = want;
  const name = d?.team_name || {};
  const pr = d?.presence || {};
  const est = d?.best?.estimate;
  const fin = d?.result?.champion_estimate;
  const hint = d ? {
    // The task's live state first: the saved session status lags behind a pause or resume.
    kind: "training",
    status: ["paused", "pausing"].includes(tstate) ? "paused" : ["running", "resuming"].includes(tstate) ? "running"
      : crashed ? "failed" : running ? "running" : d.session?.status === "running" ? "paused" : d.session?.status,
    phase: d.phase, route: d.progress?.route || 0, stage: d.progress?.stage,
    battles: d.battles || 0, estimate: est ? est[0] : null, final: fin ? fin[0] : null,
    team_name: name.name || null, sprite: name.sprite || null, format_name: formatLabel(d.format_name),
    archetype: name.archetype || null,
    tuning: pr.tuning || null, opponents: pr.opponents || null, struggling: pr.struggling || null,
    mvp: pr.mvp || null, start: startRef.current,
  } : null;
  if (hint) lastHint[id] = hint;
  useDiscord(hint || lastHint[id] || { kind: "training", status: "loading" });
}

/** What the training is doing before its first battle, from the task's own output. */
function prepStage(lines) {
  let stage = "Starting the battle simulator", replays = null;
  for (const [, l] of lines || []) {
    const m = /\[library\] read (\d+) of (\d+) replays/.exec(l);
    if (m) { replays = [Number(m[1]), Number(m[2])]; stage = "Reading recent public replays of this format"; continue; }
    if (/reading recent public replays/.test(l)) stage = "Reading recent public replays of this format";
    else if (/sample teams|tournament/.test(l)) stage = "Collecting sample and tournament teams";
    else if (/how this format is played/.test(l)) stage = "Completing your team";
    else if (/opponents:/.test(l)) stage = "Choosing opponents";
    else if (/session .* created/.test(l)) stage = "Starting the first battles";
  }
  return { stage, replays };
}

function Preparing({ task, starting }) {
  const prep = prepStage(task?.lines);
  const stage = starting ? "Starting the training" : prep.stage;
  const replays = starting ? null : prep.replays;
  useDiscord({ kind: "preparing", stage, replays });
  const frac = replays ? Math.min(1, replays[0] / Math.max(1, replays[1])) : null;
  return (
    <div className="prep">
      <Spinner />
      <div style={{ flex: 1, minWidth: 0 }}>
        <p><b>{stage}…</b></p>
        {frac != null && (
          <>
            <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={replays[1]} aria-valuenow={replays[0]} style={{ marginTop: 6 }}>
              <span style={{ width: `${Math.max(3, frac * 100)}%` }} />
            </div>
            <p className="muted small">{replays[0]} of {replays[1]} replays</p>
          </>
        )}
        <p className="muted small">PokéLab reads how this format is played, completes your team and chooses opponents. The first training of a format reads recent public replays first; this takes a few minutes once, later trainings of the same format start right away.</p>
      </div>
    </div>
  );
}

function TrainingView({ id }) {
  const { tasks, startTask, pauseTask, resumeTask, setScreen, setDraft, toast, draft } = useApp();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const [tab, setTab] = useState("overview");
  const mine = Object.values(tasks).filter((t) => t.session === id || t.argv?.includes(id)).sort((a, b) => (b.started || 0) - (a.started || 0));
  const live = mine.find((t) => LIVE.includes(t.status));
  const crashed = !live && mine[0]?.status === "failed" ? mine[0] : null;
  const tstate = live?.status;                       // running | pausing | paused | resuming | stopping
  const running = (!!live && ["running", "resuming", "stopping"].includes(tstate)) || (!live && d?.session?.status === "running");
  const warmPaused = !!live && ["paused", "pausing"].includes(tstate);

  useEffect(() => {
    let stop = false, timer;
    const load = async () => {
      try { const x = await api("GET", `/api/trainings/${id}`); if (!stop) { setD(x); setErr(null); } }
      catch (e) { if (!stop) setErr(e.message); }
      if (!stop) timer = setTimeout(load, running ? 3000 : 12000);
    };
    load();
    return () => { stop = true; clearTimeout(timer); };
  }, [id, running, tstate]);

  useTrainingPresence(id, d, running, crashed, tstate);

  if (err && !d) return <div className="page"><Notice tone="neg">{err}</Notice></div>;
  if (!d) return <TrainingSkeleton />;

  const session = d.session || {};
  const status = session.status;
  const done = d.phase === "finished";
  const res = d.result;
  const best = { sets: [], stats: [], ...(d.best || {}) };
  const locks = d.locks || {};
  const startSets = (d.start_sets || []).filter(Boolean);
  const accepted = d.accepted || [];
  const statsBy = Object.fromEntries((best.stats || []).filter(Boolean).map((s) => [s.species, s]));
  const startBy = Object.fromEntries(startSets.map((s) => [s.species, s]));
  const name = d.team_name?.name;

  const copy = async () => {
    try {
      const r = await api("GET", `/api/trainings/${id}/export`);
      await navigator.clipboard.writeText(r.export);
      toast("Team copied in Showdown's format: paste it into Showdown's teambuilder (Import from text)", "positive", 7000);
    } catch (e) { toast(`Could not copy the team: ${e.message}`, "negative", 8000); }
  };
  const save = async () => {
    try {
      await api("PUT", "/api/myteams", { name: name || `${formatLabel(d.format_name)} (trained)`, format: session.format, sets: best.sets });
      toast("Saved to My teams", "positive");
    } catch (e) { toast(`The team was not saved: ${e.message}`, "negative", 8000); }
  };
  const again = () => {
    setDraft({ ...(draft || {}), format: session.format, team: best.sets.concat(emptyTeam()).slice(0, 6), locks: {}, opponents: { kind: "meta", keys: [] }, time: "done" });
    setScreen("home");
  };
  const resume = async () => {
    if (warmPaused) return resumeTask(live.id);
    try { await startTask("resume", { session: id, budget: "4h" }); } catch (e) { toast(e.message, "negative"); }
  };

  const chip = done ? ["Finished", "pos"] : crashed ? ["Stopped by an error", "neg"]
    : tstate === "pausing" ? ["Pausing…", ""] : tstate === "paused" ? ["Paused", ""]
    : tstate === "resuming" ? ["Continuing…", ""] : tstate === "stopping" ? ["Stopping…", ""]
    : running ? ["Running", "pos"] : status === "stale" ? ["Interrupted", "warn"] : ["Paused", ""];

  return (
    <div className="page training">
      <div className="training__head">
        <div style={{ minWidth: 0 }}>
          <div className="training__title">
            {d.team_name?.species && <PokeIcon species={d.team_name.species.replace(/^Mega (.+)$/, "$1-Mega")} />}
            <span>{name || formatLabel(d.format_name)}</span>
            {d.team_name?.archetype && <span className="chip" title="The team's overall style">{d.team_name.archetype}</span>}
            <span className={`chip${chip[1] ? ` chip--${chip[1]}` : ""}`}>{chip[0]}</span>
          </div>
          <div className="muted small">
            {name ? `${formatLabel(d.format_name)} · ` : ""}Started {when(session.created_at)} · {Number(d.battles || 0).toLocaleString()} battles · {dur(session.used_s)} active
          </div>
        </div>
        <div className="actions">
          {(running || tstate === "pausing") && live && (
            <Button icon={Pause} disabled={tstate === "pausing" || tstate === "stopping"} onClick={() => pauseTask(live.id)}>
              {tstate === "pausing" ? "Pausing…" : "Pause"}
            </Button>
          )}
          {!running && !done && tstate !== "pausing" && (
            <Button variant="primary" icon={Play} disabled={tstate === "resuming"} onClick={resume}>Continue training</Button>
          )}
          {done && <Button icon={ClipboardCopy} onClick={copy}>Copy for Showdown</Button>}
          {done && <Button icon={BookMarked} onClick={save}>Save to My teams</Button>}
          {done && <Button variant="ghost" icon={RotateCcw} onClick={again}>Train again from this team</Button>}
        </div>
      </div>

      {crashed && !done && (
        <Notice tone="neg">
          The training stopped because of an error: {lastError(crashed)}. Continue training picks up from the last saved point; if it stops again, the Console tab shows what happened.
        </Notice>
      )}

      <Tabs label="Training views" value={tab} onChange={setTab} options={[
        ["overview", "Overview"], ["search", "How it decides"], ["timeline", `Timeline (${(d.events || []).length})`], ["console", "Console"],
      ]} />

      {tab === "overview" && (
        <div className="training__body">
          {!done && <PhaseSteps steps={d.phase_plan} />}
          <LiveTiles d={d} best={best} running={running} done={done} accepted={accepted} />
          {!done && <RightNow d={d} running={running} warm={warmPaused} crashed={crashed} status={status} onDetails={() => setTab("search")} />}
          {done && res && <ResultCard d={d} />}

          <Card title={done ? "Your best team" : "Best team so far"}
            actions={!done && best.estimate ? <span className="small">Wins <Interval est={best.estimate} label="during training" /> <span className="muted">(during training)</span></span> : null}>
            <div className="monGrid">
              {best.sets.map((s, i) => (
                <MonCard key={i} set={s} stats={statsBy[s.species]} compact={!done}
                  locked={Object.entries(locks).some(([k, v]) => v && (startSets[k]?.species === s.species))}
                  changed={setDiff(startBy[s.species], s)} />
              ))}
            </div>
            {!best.sets.length && <p className="muted">The first team is being put together…</p>}
            {startSets.length > 0 && <Changes start={startSets} best={best.sets} accepted={accepted} done={done} />}
          </Card>

          {d.bring?.plan?.length > 0 && <Fold title={`What to bring (${d.bring.pick || 4} of 6)`} open><BringPlan bring={d.bring} bare /></Fold>}
          {done && <ExportCard id={id} d={d} sets={best.sets} />}
          {done && <HowToPlay id={id} format={session.format} />}
          {done && <Fold title="How human the battle bots played"><BotBehaviour id={id} bots={d.bots} bare /></Fold>}
          <Fold title="Training settings (weights)" sub={done ? "Change what counts as a good result, then continue from the best team." : "Change what counts as a good result for the rest of this training."}>
            <SettingsCard id={id} d={d} running={running} done={done} bare />
          </Fold>
        </div>
      )}
      {tab === "search" && <SearchDetails d={d} />}
      {tab === "timeline" && (
        <Card title="What happened, newest first">
          <ol className="timeline timeline--tall">{(d.events || []).map((e) => <Event key={e.id} e={e} />)}</ol>
          {!(d.events || []).length && <p className="muted">Nothing yet: the first battles are being played.</p>}
        </Card>
      )}
      {tab === "console" && (
        <Card title="Console output" sub="The raw output of the training process, for troubleshooting. The Overview and Timeline say the same in plain words.">
          {(live || mine[0]) ? <TaskLog task={live || mine[0]} height={520} /> : <p className="muted">This training is not running in this window, so there is no output to show. It appears here when you continue the training.</p>}
        </Card>
      )}
    </div>
  );
}

/** Same shape as the loaded screen, so opening a training never flashes an empty page. */
function TrainingSkeleton() {
  return (
    <div className="page training">
      <div className="training__head"><div className="skel skel--title" /><div className="skel skel--btn" /></div>
      <div className="tiles">{[0, 1, 2, 3].map((i) => <div key={i} className="card skel skel--tile" />)}</div>
      <div className="card skel skel--card"><Spinner label="Loading the training" /></div>
    </div>
  );
}

function Fold({ title, sub, open, children }) {
  return (
    <details className="card fold" open={open}>
      <summary><ChevronDown {...ICON} size={16} className="fold__chev" aria-hidden="true" /><span className="fold__title">{title}</span>{sub && <span className="muted small fold__sub">{sub}</span>}</summary>
      <div className="fold__body">{children}</div>
    </details>
  );
}

function PhaseSteps({ steps }) {
  if (!steps?.length) return null;
  return (
    <ol className="steps" aria-label="Stages of the training">
      {steps.map((s, i) => (
        <li key={s.key} className={`steps__item steps__item--${s.state}`} aria-current={s.state === "now" ? "step" : undefined}>
          <span className="steps__n">{s.state === "done" ? "✓" : i + 1}</span><span>{s.title}</span>
        </li>
      ))}
    </ol>
  );
}

function LiveTiles({ d, best, running, done, accepted }) {
  const est = best.estimate;
  const p = d.progress || {};
  const budget = d.session?.budget_s;
  const left = budget ? Math.max(0, budget - (d.session?.used_s || 0)) : null;
  return (
    <div className="tiles">
      <Stat small label="Battles played" figure={Number(d.battles || 0).toLocaleString()}
        delta={running && d.rate?.per_min ? `${Math.round(d.rate.per_min)} per minute` : running ? "starting…" : "–"} />
      <Stat small label={done ? "Wins in the final check" : "Win rate so far"}
        figure={done && d.result?.champion_estimate ? pct(d.result.champion_estimate[0]) : est ? pct(est[0]) : "–"}
        delta={!done && est ? `likely ${pct(est[1], 0)}–${pct(est[2], 0)}` : done ? "on teams it never trained against" : "after the first battles"} />
      <Stat small label="Changes kept" figure={accepted.length} delta={`of ${d.tested || 0} versions tested`} />
      <Stat small label={p.route > 0 ? "Route" : "Sweep"} figure={p.route > 0 ? `${p.route + 1} of ${p.max_routes}` : `${(p.sweep || 0) + 1}`}
        delta={left != null && !done ? `${dur(left)} of time left` : p.routes_without_gain ? `${p.routes_without_gain} of ${p.routes_needed_to_stop} routes without gain` : "pass over all six Pokémon"} />
    </div>
  );
}

/** One sentence on what the training is doing, and the test it is running. */
function RightNow({ d, running, warm, crashed, status, onDetails }) {
  const p = d.progress || { stage: "Working", fraction: 0 };
  const sr = d.search;
  const state = running ? (d.rate?.per_min ? null : "Starting battles…") : crashed ? "Stopped by an error."
    : warm ? "Paused: everything stays loaded, so it continues within seconds."
    : status === "stale" ? "Interrupted (the app or computer was closed). Continue where it stopped." : "Paused.";
  return (
    <Card title={`Right now: ${p.stage}`} actions={sr ? <Button variant="ghost" onClick={onDetails}>How it decides</Button> : null}>
      <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((p.fraction || 0) * 100)}>
        <span style={{ width: `${Math.max(2, (p.fraction || 0) * 100)}%` }} />
      </div>
      {state && <p className="muted small" style={{ marginTop: 8 }}>{state}</p>}
      {sr?.phase === "screen" && <ScreenNow sr={sr} />}
      {(sr?.phase === "challenge" || sr?.phase === "route_duel") && <DuelNow sr={sr} />}
      {!sr && d.phase === "bring" && <p className="small" style={{ marginTop: 10 }}>Testing which Pokémon to bring and lead with against the opponents met most often. Each choice plays real battles; one is used only when it clearly beats the bot's own pick.</p>}
      {!sr && d.phase === "final" && <p className="small" style={{ marginTop: 10 }}>Playing the best team against opponents it never trained against, so the final win rate is not flattered by the training itself.</p>}
      {!sr && ["init", "measuring", "slot_start"].includes(d.phase) && <p className="small" style={{ marginTop: 10 }}>Measuring the current team against the meta before trying changes, so every change is compared with a known starting point.</p>}
    </Card>
  );
}

function ScreenNow({ sr }) {
  const top = (sr.versions || []).slice(0, 5);
  return (
    <div className="now">
      <p className="small"><b>Comparing {sr.versions?.length || 0} versions of {sr.species}</b> (sweep {sr.sweep + 1}). Battles go to the versions most likely to be best.
        {" "}It moves on to a head-to-head when one reaches a {pct(sr.stop_at, 0)} chance of being best, and skips this Pokémon when the leader has under a {pct(sr.prune_below, 0)} chance of beating the current team.</p>
      <ul className="bars">
        {top.map((v) => (
          <li key={v.change}>
            <span className="bars__label" title={v.change}>{v.change.replace(/^[^:]+:\s*/, "")}</span>
            <span className="bars__track"><span style={{ width: `${Math.round((v.p_best || 0) * 100)}%` }} /></span>
            <span className="bars__val num">{v.p_best == null ? "–" : pct(v.p_best, 0)} <span className="muted">· {v.battles} battles</span></span>
          </li>
        ))}
      </ul>
      <p className="muted small">
        {sr.versions?.some((v) => v.p_best == null) ? `Every version first plays ${sr.min_each} battles. ` : ""}
        {sr.p_beats_current != null && `Leader vs current team: ${pct(sr.p_beats_current, 0)} chance it is better. `}
        Battles used on this Pokémon: {sr.used} of {sr.budget}.
      </p>
    </div>
  );
}

function DuelNow({ sr }) {
  const span = sr.upper - sr.lower;
  const pos = Math.min(1, Math.max(0, (sr.llr - sr.lower) / span));
  const zero = (0 - sr.lower) / span;
  return (
    <div className="now">
      <p className="small"><b>Head-to-head: {sr.change}</b>. Both versions play the same opponents in pairs; only pairs with different results count as evidence.</p>
      <div className="evidence" aria-label={`Evidence ${sr.llr} between ${sr.lower} and ${sr.upper}`}>
        <span className="evidence__end evidence__end--neg">Reject</span>
        <span className="evidence__track"><span className="evidence__zero" style={{ left: `${zero * 100}%` }} /><span className="evidence__dot" style={{ left: `${pos * 100}%` }} /></span>
        <span className="evidence__end evidence__end--pos">Keep</span>
      </div>
      <p className="muted small">
        {sr.pairs} pairs played: the new version won {sr.cand_only} where the current one lost, and lost {sr.current_only} where it won.
        {" "}Evidence {sr.llr.toFixed(2)} (keeps at {sr.upper.toFixed(2)}, rejects at {sr.lower.toFixed(2)}; decides by {sr.max_pairs} pairs at the latest).
      </p>
    </div>
  );
}

/** The numbers behind the decisions, with what they mean. */
function SearchDetails({ d }) {
  const sr = d.search;
  return (
    <div className="training__body">
      <Card title="How the training decides">
        <p className="small">The training improves the team one Pokémon at a time. For the Pokémon in turn it builds versions that differ in one thing (a move, item, ability, nature, spread or another Pokémon) and decides in two steps:</p>
        <ol className="small explain">
          <li><b>Screening.</b> All versions play battles; each next battle goes to a version that might be the best (Thompson sampling). From the results it works out each version's chance of being the best one. When one reaches {pct(sr?.stop_at ?? 0.8, 0)}, it goes to step 2. If the leader has less than {pct(sr?.prune_below ?? 0.15, 0)} chance of beating the current team, the Pokémon stays as it is.</li>
          <li><b>Head-to-head.</b> The leader and the current team play the same opponents in pairs. Pairs both win or both lose say nothing; the others are evidence. A sequential test (SPRT) adds the evidence up after every pair and stops as soon as it is clear: it keeps the change when the new version is better, or rejects it when it is not ahead by the margin below.</li>
        </ol>
      </Card>
      {sr?.phase === "screen" && (
        <Card title={`Screening: ${sr.versions?.length || 0} versions of ${sr.species}`}>
          <div className="scroll">
            <table className="table">
              <thead><tr><th>Version</th><th className="num">Battles</th><th className="num">Wins</th><th className="num">Win rate</th><th className="num">Chance best</th></tr></thead>
              <tbody>{(sr.versions || []).map((v) => (
                <tr key={v.change}><td>{v.change}</td><td className="num">{v.battles}</td><td className="num">{v.wins}</td>
                  <td className="num">{v.battles ? pct(v.wins / v.battles, 0) : "–"}</td><td className="num">{v.p_best == null ? "–" : pct(v.p_best, 1)}</td></tr>
              ))}</tbody>
            </table>
          </div>
          <dl className="kv small" style={{ marginTop: 10 }}>
            <dt>Minimum battles per version</dt><dd>{sr.min_each}</dd>
            <dt>Go to head-to-head at</dt><dd>{pct(sr.stop_at, 0)} chance of being best (or when the battle budget is used)</dd>
            <dt>Keep the Pokémon as is below</dt><dd>{pct(sr.prune_below, 0)} chance that the leader beats the current team</dd>
            <dt>Leader beats current team</dt><dd>{sr.p_beats_current == null ? "after the minimum battles" : pct(sr.p_beats_current, 1)}</dd>
            <dt>Battle budget for this Pokémon</dt><dd>{sr.used} of {sr.budget} used</dd>
          </dl>
        </Card>
      )}
      {(sr?.phase === "challenge" || sr?.phase === "route_duel") && (
        <Card title={`Head-to-head: ${sr.change}`}>
          <DuelNow sr={sr} />
          <dl className="kv small" style={{ marginTop: 10 }}>
            <dt>Pairs played</dt><dd>{sr.pairs} of at most {sr.max_pairs}</dd>
            <dt>Pairs the new version won alone</dt><dd>{sr.cand_only}</dd>
            <dt>Pairs the current team won alone</dt><dd>{sr.current_only}</dd>
            <dt>Evidence (log-likelihood ratio)</dt><dd>{sr.llr.toFixed(3)}</dd>
            <dt>Keep the change at</dt><dd>{sr.upper.toFixed(3)} = ln(1/α), α = {pct(sr.alpha, 0)}: at most a {pct(sr.alpha, 0)} chance of keeping a change that is not better</dd>
            <dt>Reject the change at</dt><dd>{sr.lower.toFixed(3)} = ln(β), β = {pct(sr.beta, 0)}: at most a {pct(sr.beta, 0)} chance of missing a real {Math.round(sr.delta1 * 100)}-point gain</dd>
            <dt>Gain it looks for</dt><dd>{Math.round(sr.delta1 * 100)} percentage points over the current {pct(sr.base, 0)} win rate</dd>
          </dl>
        </Card>
      )}
      {!sr && <Card title="Current step"><p className="muted small">{d.progress?.stage}: no comparison is running at this moment{d.phase === "finished" ? " (the training is finished)" : ""}.</p></Card>}
      <Card title="Routes and opponents">
        <dl className="kv small">
          <dt>Knowledge of the format</dt><dd>{d.field?.knowledge || "–"}</dd>
          <dt>Opponents</dt><dd>{d.field ? `${d.field.teams} teams (${d.field.source}); ${d.field.holdout} kept aside for the final check` : "–"}</dd>
          <dt>Routes</dt><dd>{(d.routes || []).length ? d.routes.map((r) => `route ${r.route + 1}: ${r.sweeps} sweep(s)${r.estimate ? `, ${pct(r.estimate[0])}` : ""}`).join(" · ") : "first route running"}</dd>
          <dt>Stops when</dt><dd>{d.progress?.routes_needed_to_stop} rebuilt routes in a row end worse than the best team, or the time limit is reached</dd>
        </dl>
      </Card>
    </div>
  );
}

function SettingsCard({ id, d, running, done, bare }) {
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
  const Wrap = bare ? "div" : Card;
  const wrapProps = bare ? {} : { title: "Training settings", sub: done
    ? "Not happy with the team? Change what counts as a good result or how the training searches, then continue from the best team."
    : "Changes apply to the rest of this training." };
  return (
    <Wrap {...wrapProps}>
      <TrainingSettings levels={levels} onChange={setLevels} />
      <div className="actions" style={{ marginTop: 12 }}>
        {done && <Button variant="primary" icon={Play} disabled={busy} onClick={() => apply(true)}>Continue training with these settings</Button>}
        {!done && running && <Button variant="primary" disabled={busy || !dirty} onClick={() => apply(false)}>Apply now</Button>}
        {!done && !running && <Button disabled={busy || !dirty} onClick={() => apply(false)}>Save settings</Button>}
        {defs && !done && <span className="muted small">{changedCount(defs, d.settings)} changed from the defaults in this training</span>}
      </div>
    </Wrap>
  );
}

/** Bring N of 6: what to bring and lead against each common opponent, as a table or as cards. */
function BringPlan({ bring, bare }) {
  const [view, setView] = useState(() => { try { return localStorage.getItem("pokelab.bringView") || "table"; } catch { return "table"; } });
  const pickView = (v) => { setView(v); try { localStorage.setItem("pokelab.bringView", v); } catch { /* */ } };
  const plan = bring.plan.filter((e) => e.recommend?.bring?.length);
  const leads = bring.leads || 2;
  const pick = bring.pick || 4;
  const clear = plan.filter((e) => e.recommend.clear).length;
  const rate = (wn) => (wn && wn[1] ? `${wn[0]} of ${wn[1]}` : "–");
  const verdict = (e) => e.recommend.clear
    ? <span className="chip chip--pos">Better in testing</span>
    : <span className="chip">About as good</span>;
  const why = (e) => e.recommend.clear
    ? `Won ${rate(e.rate)} test battles; the bot's own pick won ${rate(e.auto)}.`
    : e.recommend.source === "bot"
      ? `This is what the bot picked itself; no tested alternative did clearly better (${rate(e.auto)} won).`
      : `Did best in testing (${rate(e.rate)} won) but not clearly better than the bot's own pick (${rate(e.auto)}).`;
  const icons = (list) => (list || []).map((sp) => <PokeIcon key={sp} species={sp} title={sp} />);
  const rest = (e) => e.recommend.bring.filter((x) => !e.recommend.lead.includes(x));
  return (
    <Card title={bare ? null : `What to bring (${pick} of 6)`} className={bare ? "card--bare" : ""} actions={
      <Segmented small label="Show as" value={view} onChange={pickView} options={[["table", "Table"], ["cards", "Cards"]]} />}>
      <p className="muted small" style={{ marginTop: 0 }}>
        Against the {plan.length} opponent teams the training met most often, it tested which {pick} to bring and which {leads === 2 ? "two lead" : "one leads"}, with real battles.
        {" "}{clear ? `${clear} choice${clear === 1 ? "" : "s"} won more often than the bot's own pick (less than a 20% chance of luck) and ${clear === 1 ? "is" : "are"} used from now on; the others are good choices rather than proven best ones.` : "No choice beat the bot's own pick clearly, so these are good choices rather than proven best ones."}
      </p>
      {view === "table" ? (
        <div className="scroll">
          <table className="table bringtable">
            <thead><tr><th>Opponent</th><th>Lead</th><th>Also bring</th><th>Test result</th></tr></thead>
            <tbody>
              {plan.map((e) => (
                <tr key={e.opp}>
                  <td><TeamStrip species={e.opp_species} /></td>
                  <td><span className="bring__icons">{icons(e.recommend.lead)}</span><div className="small">{e.recommend.lead.join(" + ")}</div></td>
                  <td><span className="bring__icons">{icons(rest(e))}</span><div className="small">{rest(e).join(", ")}</div></td>
                  <td>{verdict(e)}<div className="muted small">{why(e)}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="bringcards">
          {plan.map((e) => (
            <div key={e.opp} className="bringcard">
              <div className="muted small">Against</div>
              <TeamStrip species={e.opp_species} />
              <div className="bringcard__row"><span className="muted small">Lead</span><span className="bring__icons">{icons(e.recommend.lead)}</span><span className="small">{e.recommend.lead.join(" + ")}</span></div>
              <div className="bringcard__row"><span className="muted small">Also bring</span><span className="bring__icons">{icons(rest(e))}</span><span className="small">{rest(e).join(", ")}</span></div>
              <div>{verdict(e)}</div>
              <div className="muted small">{why(e)}</div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

const BEHAVIOUR = [
  ["switches", "Switches per turn", (x) => x.toFixed(2)],
  ["protect", "Moves that are Protect", (x) => pct(x, 0)],
  ["status", "Moves that do no damage", (x) => pct(x, 0)],
  ["gimmick_share", "Games with Mega or Tera", (x) => pct(x, 0)],
  ["gimmick_turn", "First Mega or Tera on turn", (x) => x.toFixed(1)],
  ["turns", "Game length (turns)", (x) => x.toFixed(1)],
];

/** How human the bots played: their battles next to recent public games of the format. */
function BotBehaviour({ id, bots, bare }) {
  const [d, setD] = useState(null);
  useEffect(() => {
    let stop = false, t;
    const load = () => api("GET", `/api/trainings/${id}/behaviour`).then((x) => {
      if (stop) return;
      setD(x);
      if (x?.status === "working") t = setTimeout(load, 4000);
    }).catch(() => {});
    load();
    return () => { stop = true; clearTimeout(t); };
  }, [id]);
  const b = d?.bots || {}, p = d?.players || {};
  return (
    <Card title={bare ? null : "How human did the bots play?"} className={`behaviour${bare ? " card--bare" : ""}`}>
      {!d || d.status === "working" ? (
        <div className="prep"><Spinner /><p className="muted small">Comparing the training's battles with recent public games of this format…</p></div>
      ) : !b.n || !p.n ? (
        <p className="muted small">Not enough games to compare{!p.n ? " (no public replays of this format could be read)" : ""}.</p>
      ) : (
        <>
          <p style={{ marginTop: 0 }}>
            <b>{pct(d.similarity, 0)} similar</b> to how players play this format, over {b.battles} of the training's battles
            ({bots === "smart" ? "smart bots" : bots === "mix" ? "fast and smart bots" : "fast bots"}) and {p.replays} recent public games.
          </p>
          <div className="scroll">
            <table className="table">
              <thead><tr><th></th><th className="num">Players</th><th className="num">Bots</th></tr></thead>
              <tbody>
                {BEHAVIOUR.map(([k, label, f]) => (
                  <tr key={k}><td>{label}</td>
                    <td className="num">{p[k] == null ? "–" : f(p[k])}</td>
                    <td className="num">{b[k] == null ? "–" : f(b[k])}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted small">The closer the bots play to people, the better a team trained against them holds up on the ladder. Large gaps show what the bots underrate (for example switching), so a team may need to cover that itself.</p>
        </>
      )}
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
        {r.bring_plan_used > 0 && ` The final check used the trained bring choices against ${r.bring_plan_used} of these opponents that resemble the ones it trained against.`}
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
    return <p className="muted small" style={{ marginTop: 10 }}>{done ? "None of the tested changes beat the team PokéLab started from." : "No change has beaten the starting team yet."}</p>;
  }
  return (
    <details className="changes" open={accepted.length <= 8}>
      <summary>What training changed ({accepted.length})</summary>
      <ul>
        {accepted.map((a, i) => <li key={i}>{String(a.change || "a change").replace(/\s*\(\d+%\)$/, "")}</li>)}
      </ul>
      {lines.length > 0 && <p className="muted small">{lines.join(" · ")}</p>}
    </details>
  );
}

function ExportCard({ id, d, sets }) {
  const [text, setText] = useState("");
  useEffect(() => { api("GET", `/api/trainings/${id}/export`).then((r) => setText(r.export)).catch(() => {}); }, [id]);
  return (
    <Card title="Share and export" sub="Copy or upload the team, save a picture of it, or print a guide for entering it in the game.">
      <ExportPanel sets={sets} text={text} name={d.team_name?.name || formatLabel(d.format_name)}
        format={formatLabel(d.format_name)} formatId={d.session?.format} archetype={d.team_name?.archetype} />
    </Card>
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
  const { toast } = useApp();
  const build = async () => {
    try {
      const r = await api("GET", `/api/trainings/${id}/export`);
      const saved = await api("PUT", "/api/team", { path: `teams/trained/${id}.txt`, text: r.export });
      const tk = await startTask("plan", { team: saved.saved, format });
      setTaskId(tk.id);
    } catch (e) { toast(`The game plan could not be started: ${e.message}`, "negative", 8000); }
  };
  return (
    <Card title="How to play it">
      {path ? <ReportFrame path={path} height={720} title="Game plan" printable /> : t && t.status === "running" ? (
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

function Event({ e }) {
  const at = new Date(e.at);
  const t = Number.isNaN(at.getTime()) ? "" : at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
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
    default: text = String(e.kind);
  }
  return (
    <li className={`timeline__item${tone ? ` timeline__item--${tone}` : ""}`}>
      <span className="timeline__t muted num">{t}</span>
      {e.species && <PokeIcon species={e.species} />}
      <span>{text}</span>
    </li>
  );
}
