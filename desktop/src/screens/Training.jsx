import { useEffect, useMemo, useRef, useState } from "react";
import { BookMarked, ChevronDown, ClipboardCopy, Map, Pause, Play, RotateCcw } from "lucide-react";
import { api } from "../lib/api.js";
import { useDiscord } from "../lib/discord.js";
import { emptyTeam, formatLabel } from "../lib/dex.js";
import { useApp } from "../state/store.jsx";
import { MonCard, PokeIcon, setDiff, TeamStrip } from "../components/poke.jsx";
import { Interval, pct, ReportFrame, TaskLog } from "../components/lab.jsx";
import { Button, Card, ICON, Notice, Segmented, Spinner } from "../components/ui.jsx";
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
    const failed = task && !["running", "stopping"].includes(task.status);
    return (
      <div className="page">
        <Card title="Preparing the training">
          {failed ? <Notice tone="neg">The training could not start. {task.lines?.slice(-3).map((l) => l[1]).join(" ")}</Notice> : (
            <Preparing task={task} />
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
function useTrainingPresence(d, running, crashed) {
  const startRef = useRef(null);
  const used = d?.session?.used_s || 0;
  const want = Date.now() - used * 1000;
  if (!running) startRef.current = null;
  else if (startRef.current == null || Math.abs(startRef.current - want) > 90000) startRef.current = want;
  const name = d?.team_name || {};
  const pr = d?.presence || {};
  const est = d?.best?.estimate;
  const fin = d?.result?.champion_estimate;
  useDiscord(d ? {
    kind: "training", status: running ? "running" : crashed ? "failed" : d.session?.status,
    phase: d.phase, route: d.progress?.route || 0, stage: d.progress?.stage,
    battles: d.battles || 0, estimate: est ? est[0] : null, final: fin ? fin[0] : null,
    team_name: name.name || null, sprite: name.sprite || null, format_name: formatLabel(d.format_name),
    tuning: pr.tuning || null, opponents: pr.opponents || null, struggling: pr.struggling || null,
    mvp: pr.mvp || null, start: startRef.current,
  } : null);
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

function Preparing({ task }) {
  const { stage, replays } = prepStage(task?.lines);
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
        <p className="muted small">PokeLab reads how this format is played, completes your team and chooses opponents. The first training of a format reads recent public replays first; this takes a few minutes once, later trainings of the same format start right away.</p>
      </div>
    </div>
  );
}

function TrainingView({ id }) {
  const { tasks, startTask, stopTask, setScreen, setDraft, toast, draft } = useApp();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  const mine = Object.values(tasks).filter((t) => t.session === id || t.argv?.includes(id)).sort((a, b) => (b.started || 0) - (a.started || 0));
  const live = mine.find((t) => ["running", "stopping"].includes(t.status));
  const crashed = !live && mine[0]?.status === "failed" ? mine[0] : null;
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

  useTrainingPresence(d, running, crashed);

  if (err && !d) return <div className="page"><Notice tone="neg">{err}</Notice></div>;
  if (!d) return <div className="page"><Spinner /></div>;

  const session = d.session || {};
  const status = session.status;
  const done = d.phase === "finished";
  const p = d.progress || { stage: "Working", fraction: 0 };
  const res = d.result;
  const best = { sets: [], stats: [], ...(d.best || {}) };
  const locks = d.locks || {};
  const startSets = (d.start_sets || []).filter(Boolean);
  const accepted = d.accepted || [];
  const statsBy = Object.fromEntries((best.stats || []).filter(Boolean).map((s) => [s.species, s]));
  const startBy = Object.fromEntries(startSets.map((s) => [s.species, s]));

  const copy = async () => {
    try {
      const r = await api("GET", `/api/trainings/${id}/export`);
      await navigator.clipboard.writeText(r.export);
      toast("Team copied in Showdown's format: paste it into Showdown's teambuilder (Import from text)", "positive", 7000);
    } catch (e) { toast(`Could not copy the team: ${e.message}`, "negative", 8000); }
  };
  const save = async () => {
    try {
      await api("PUT", "/api/myteams", { name: `${formatLabel(d.format_name)} (trained)`, format: session.format, sets: best.sets });
      toast("Saved to My teams", "positive");
    } catch (e) { toast(`The team was not saved: ${e.message}`, "negative", 8000); }
  };
  const again = () => {
    setDraft({ ...(draft || {}), format: session.format, team: best.sets.concat(emptyTeam()).slice(0, 6), locks: {}, opponents: { kind: "meta", keys: [] }, time: "done" });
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
          <div className="muted small">Started {when(session.created_at)} · {Number(d.battles || 0).toLocaleString()} battles · {dur(session.used_s)}</div>
        </div>
        <div className="actions">
          {running && live && <Button icon={Pause} onClick={() => stopTask(live.id)}>{live.status === "stopping" ? "Stopping…" : "Pause"}</Button>}
          {!running && !done && <Button variant="primary" icon={Play} onClick={resume}>Continue training</Button>}
          {done && <Button icon={ClipboardCopy} onClick={copy}>Copy for Showdown</Button>}
          {done && <Button icon={BookMarked} onClick={save}>Save to My teams</Button>}
          {done && <Button variant="ghost" icon={RotateCcw} onClick={again}>Train again from this team</Button>}
        </div>
      </div>

      {crashed && !done && (
        <Notice tone="neg">
          The training stopped because of an error: {lastError(crashed)}. Continue training picks up from the last saved point; if it stops again, the details below help to find out why.
        </Notice>
      )}

      {!done && (
        <Card title={p.stage}>
          <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round((p.fraction || 0) * 100)}>
            <span style={{ width: `${Math.max(2, (p.fraction || 0) * 100)}%` }} />
          </div>
          <div className="progress__meta muted small">
            <span>{running ? (d.rate?.per_min ? `${Math.round(d.rate.per_min)} battles per minute` : "Starting battles…") : crashed ? "Stopped by an error." : status === "stale" ? "Interrupted (the app or computer was closed). Continue where it stopped." : "Paused."}</span>
            <span>{d.tested || 0} change{d.tested === 1 ? "" : "s"} tested · {accepted.length} kept</span>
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
              locked={Object.entries(locks).some(([k, v]) => v && (startSets[k]?.species === s.species))}
              changed={setDiff(startBy[s.species], s)} />
          ))}
        </div>
        {!best.sets.length && <p className="muted">The first team is being put together…</p>}
        {startSets.length > 0 && <Changes start={startSets} best={best.sets} accepted={accepted} done={done} />}
      </Card>

      <SettingsCard id={id} d={d} running={running} done={done} />

      {d.bring?.plan?.length > 0 && <BringPlan bring={d.bring} />}
      {done && <HowToPlay id={id} format={session.format} />}
      {done && <BotBehaviour id={id} bots={d.bots} />}

      <Advanced d={d} live={live || crashed} />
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

/** Bring N of 6: what to bring and lead against each common opponent, as a table or as cards. */
function BringPlan({ bring }) {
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
    <Card title={`What to bring (${pick} of 6)`} actions={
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
function BotBehaviour({ id, bots }) {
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
    <Card title="How human did the bots play?" className="behaviour">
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
    return <p className="muted small" style={{ marginTop: 10 }}>{done ? "None of the tested changes beat the team PokeLab started from." : "No change has beaten the starting team yet."}</p>;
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
            {(d.events || []).map((e) => <Event key={e.id} e={e} />)}
          </ol>
          {live && <TaskLog task={live} height={240} />}
        </div>
      )}
    </div>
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
