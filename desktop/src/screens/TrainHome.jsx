import { IllegalChip, LegalityNotice } from "../components/Legality.jsx";
import { useEffect, useState } from "react";
import { BookMarked, Library, Play, Sparkles, Swords, Users } from "lucide-react";
import { api } from "../lib/api.js";
import { emptyTeam, formatLabel, usePool } from "../lib/dex.js";
import { useDiscord } from "../lib/discord.js";
import { useApp } from "../state/store.jsx";
import { FormatPicker } from "../components/FormatPicker.jsx";
import { LibraryBrowser, libraryToSets } from "../components/LibraryBrowser.jsx";
import { TeamEditor } from "../components/TeamEditor.jsx";
import { TeamStrip } from "../components/poke.jsx";
import { useApi, pct } from "../components/lab.jsx";
import { Button, Card, Dialog, ICON, Notice, Segmented } from "../components/ui.jsx";
import { changedCount, TrainingSettings, useSettingDefs } from "../components/TrainingSettings.jsx";

const DEFAULT_DRAFT = { format: "gen9championsbssregmd", team: emptyTeam(), locks: {}, opponents: { kind: "meta", keys: [] }, time: "done", settings: null, bots: "fast" };

/** A draft saved by this or an older version, with every field present and of the right shape. */
function normalizeDraft(draft) {
  const d = { ...DEFAULT_DRAFT, ...(draft && typeof draft === "object" ? draft : {}) };
  if (typeof d.format !== "string" || !d.format) d.format = DEFAULT_DRAFT.format;
  d.team = Array.isArray(d.team) ? d.team.map((x) => (x && typeof x === "object" && x.species ? x : null)) : emptyTeam();
  if (!d.team.length) d.team = emptyTeam();
  d.locks = d.locks && typeof d.locks === "object" ? d.locks : {};
  const o = d.opponents && typeof d.opponents === "object" ? d.opponents : {};
  d.opponents = { kind: o.kind === "teams" ? "teams" : "meta", keys: Array.isArray(o.keys) ? o.keys : [] };
  if (!["done", "1h", "8h"].includes(d.time)) d.time = "done";
  if (!["fast", "smart", "mix"].includes(d.bots)) d.bots = "fast";
  if (d.settings && typeof d.settings !== "object") d.settings = null;
  return d;
}

const BOTS = [["fast", "Fast"], ["smart", "Smart"], ["mix", "Mix"]];
const BOTS_HINT = {
  fast: "Both sides play by quick rules. Most battles per minute.",
  smart: "Both sides think one turn ahead (who moves first, knock-outs, switches). Won 57% against the fast bots in testing, at about the same speed.",
  mix: "Half of the battles fast, half smart: a team must work against both styles.",
};
const TIME = [["done", "Until it's done"], ["1h", "About 1 hour"], ["8h", "Overnight (8 h)"]];
const TIME_S = { done: 12 * 3600, "1h": 3600, "8h": 8 * 3600 };

export default function TrainHome() {
  const { draft, setDraft, startTask, setScreen, toast } = useApp();
  const d = normalizeDraft(draft);
  // Functional update: several fields may change in one click (team and locks), each on the latest draft.
  const set = (k, v) => setDraft((old) => { const cur = normalizeDraft(old); return { ...cur, [k]: typeof v === "function" ? v(cur[k]) : v }; });
  const { pool, error: poolError, retry: retryPool } = usePool(d.format);
  const [step, setStep] = useState(d.format ? 2 : 1);
  const [libOpen, setLibOpen] = useState(false);
  const [mineOpen, setMineOpen] = useState(false);
  const [oppOpen, setOppOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const defs = useSettingDefs();
  const nChanged = changedCount(defs, d.settings);
  const size = Math.min(6, pool?.format?.maxTeamSize || 6);
  const filled = d.team.filter(Boolean).length;
  useDiscord({ kind: step === 2 && filled ? "build" : "home", format_name: pool ? formatLabel(pool.format.name) : null });

  const start = async () => {
    setBusy(true);
    setScreen("training", { starting: true });          // show progress at once, not after the request
    try {
      const t = await startTask("auto", {
        format: d.format, sets: d.team.slice(0, size), locks: d.locks,
        opponents: d.opponents, budget_s: TIME_S[d.time] || null, settings: d.settings || null,
        bots: pool?.format?.gameType === "doubles" ? "fast" : d.bots,
        name: `${formatLabel(pool?.format?.name || d.format)}`,
      });
      if (t.status === "queued") {
        setScreen("home");
        toast(`Queued (number ${t.queue || 1}): it starts by itself when the current training pauses or finishes.`, "neutral", 8000);
      } else setScreen("training", { task: t.id });
    } catch (e) { setScreen("home"); toast(e.message, "negative", 9000); }
    finally { setBusy(false); }
  };

  return (
    <div className="page">
      <LegalityNotice />
      <Trainings />
      <Card title="New training" className="wizard">
        <ol className="wsteps">
          <Step n={1} title="Format" open={step === 1} onOpen={() => setStep(1)}
            summary={pool ? formatLabel(pool.format.name) : d.format}>
            <FormatPicker value={d.format} onChange={(f) => { setDraft({ ...d, format: f, team: emptyTeam(), locks: {}, opponents: { kind: "meta", keys: [] } }); setStep(2); }} />
          </Step>
          <Step n={2} title="Team" open={step === 2} onOpen={() => setStep(2)}
            summary={filled ? <TeamStrip species={d.team.filter(Boolean).map((s) => s.species)} size={size} /> : "PokéLab builds the whole team"}>
            <p className="muted">Start empty and PokéLab builds the whole team, or start from a team and lock (🔒) the Pokémon you want to keep. Everything else is open to change: Pokémon, moves, items, abilities, natures and {pool?.format?.statSystem === "statpoints" ? "Stat Points" : "EVs/IVs"}.</p>
            <div className="actions" style={{ marginBottom: 12 }}>
              <Button icon={Library} onClick={() => setLibOpen(true)}>Start from a library team</Button>
              <Button icon={BookMarked} onClick={() => setMineOpen(true)}>Start from my teams</Button>
            </div>
            {pool ? <TeamEditor format={d.format} team={d.team} setTeam={(f) => set("team", f)} locks={d.locks} setLocks={(f) => set("locks", f)} />
              : poolError ? <Notice tone="warn">The Pokémon of this format could not be loaded ({poolError}). <button type="button" className="linkbtn" onClick={retryPool}>Try again</button></Notice>
                : <p className="muted">Loading the Pokémon of this format…</p>}
            <div className="actions" style={{ marginTop: 14 }}><Button variant="primary" onClick={() => setStep(3)}>Next</Button></div>
          </Step>
          <Step n={3} title="Opponents and time" open={step === 3} onOpen={() => setStep(3)}
            summary={`${d.opponents.kind === "teams" ? `${d.opponents.keys.length} chosen teams` : "Current meta"} · ${TIME.find((t) => t[0] === d.time)?.[1]}${d.bots !== "fast" && pool?.format?.gameType !== "doubles" ? ` · ${d.bots} bots` : ""}${nChanged ? ` · ${nChanged} settings changed` : ""}`}>
            <div className="field-row">
              <span className="field-row__label">Train against</span>
              <Segmented value={d.opponents.kind} onChange={(k) => { set("opponents", { ...d.opponents, kind: k }); if (k === "teams") setOppOpen(true); }}
                options={[["meta", "The current meta", Users], ["teams", "Teams I choose", Swords]]} label="Opponents" />
            </div>
            <p className="muted small">
              {d.opponents.kind === "meta"
                ? "The most played teams of this format, weighted by how often they are played. A quarter of them is kept aside to check the final team fairly."
                : <>Training uses only these teams{d.opponents.keys.length ? <> ({d.opponents.keys.length} chosen, <button type="button" className="linkbtn" onClick={() => setOppOpen(true)}>change</button>)</> : <> (<button type="button" className="linkbtn" onClick={() => setOppOpen(true)}>choose teams</button>)</>}. The final result then also comes from these teams.</>}
            </p>
            <div className="field-row">
              <span className="field-row__label">Time</span>
              <Segmented value={d.time} onChange={(v) => set("time", v)} options={TIME} label="Time" />
            </div>
            <p className="muted small">
              {d.time === "done" ? "Training stops by itself when nothing it tries improves the team any more (usually a few hours; at most 12)." : "Training stops at the time limit and shows the best team found so far."}
              {" "}You can stop it at any time and continue later.
            </p>
            <div className="field-row">
              <span className="field-row__label">Battle bots</span>
              {pool?.format?.gameType === "doubles" ? (
                <span className="muted small">Fast: in doubles the fast bots are the strongest PokéLab has (a smarter version tested no better).</span>
              ) : (
                <Segmented value={d.bots} onChange={(v) => set("bots", v)} options={BOTS} label="Battle bots" />
              )}
            </div>
            {pool?.format?.gameType !== "doubles" && <p className="muted small">{BOTS_HINT[d.bots]}</p>}
            {d.opponents.kind === "teams" && !d.opponents.keys.length && <Notice tone="warn">Choose at least one team to train against.</Notice>}
            <div className="field-row">
              <span className="field-row__label">Training settings</span>
              <button type="button" className="linkbtn" aria-expanded={showSettings} onClick={() => setShowSettings((x) => !x)}>
                {showSettings ? "Hide" : nChanged ? `${nChanged} changed: show` : "Defaults: adjust rewards and training"}
              </button>
            </div>
            {showSettings && <TrainingSettings levels={d.settings} onChange={(v) => set("settings", v)} />}
            <div className="actions" style={{ marginTop: 14 }}>
              <Button variant="primary" size="lg" icon={Play} onClick={start}
                disabled={busy || (d.opponents.kind === "teams" && !d.opponents.keys.length)}>Start training</Button>
            </div>
          </Step>
        </ol>
      </Card>

      <Dialog open={libOpen} onClose={() => setLibOpen(false)} wide title="Start from a library team" className="dialog--tall">
        <LibraryBrowser format={d.format} useLabel="Start from this team"
          onUse={(det) => { setDraft({ ...d, team: libraryToSets(det).concat(emptyTeam()).slice(0, size), locks: {} }); setLibOpen(false); }} />
      </Dialog>
      <Dialog open={oppOpen} onClose={() => setOppOpen(false)} wide title="Choose teams to train against" className="dialog--tall"
        footer={<Button variant="primary" onClick={() => setOppOpen(false)}>Done ({d.opponents.keys.length} chosen)</Button>}>
        <LibraryBrowser format={d.format} pickMode picked={d.opponents.keys}
          setPicked={(keys) => set("opponents", { kind: "teams", keys })} />
      </Dialog>
      <MyTeamsDialog open={mineOpen} format={d.format} onClose={() => setMineOpen(false)}
        onPick={(t) => { setDraft({ ...d, team: (t.sets || []).concat(emptyTeam()).slice(0, size), locks: t.locks || {} }); setMineOpen(false); }} />
    </div>
  );
}

function Step({ n, title, open, onOpen, summary, children }) {
  return (
    <li className={`wstep${open ? " is-open" : ""}`}>
      <button type="button" className="wstep__head" onClick={onOpen} aria-expanded={open}>
        <span className="wstep__n">{n}</span>
        <span className="wstep__title">{title}</span>
        {!open && <span className="wstep__summary">{summary}</span>}
      </button>
      {open && <div className="wstep__body">{children}</div>}
    </li>
  );
}

function MyTeamsDialog({ open, format, onClose, onPick }) {
  const [teams, setTeams] = useState(null);
  useEffect(() => { if (open) api("GET", `/api/myteams?format=${encodeURIComponent(format)}`).then(setTeams).catch(() => setTeams([])); }, [open, format]);
  return (
    <Dialog open={open} onClose={onClose} title="Start from my teams">
      {!teams ? null : !teams.length ? <p className="muted">No saved teams for this format yet. Save one from Teams or from a training's results.</p> : (
        <ul className="plainlist">
          {teams.map((t) => (
            <li key={t.id}>
              <button type="button" className="list-btn listrow" onClick={() => onPick(t)}>
                <TeamStrip species={(t.sets || []).filter(Boolean).map((s) => s.species)} />
                <span>{t.name}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}

/** Running and recent trainings. */
function Trainings() {
  const { setScreen, running, stopTask } = useApp();
  const { data } = useApi("/api/trainings", [running.length], { every: 5000 });
  const queued = running.filter((t) => t.status === "queued").sort((a, b) => (a.queue || 0) - (b.queue || 0));
  const list = Array.isArray(data) ? data : [];
  const preparing = running.filter((t) => t.kind === "auto" && !t.session && t.status !== "queued");
  if (!list.length && !preparing.length && !queued.length) {
    return (
      <div className="hero">
        <Sparkles {...ICON} size={22} aria-hidden="true" />
        <div>
          <h2 className="hero__title">Find the strongest version of your team</h2>
          <p className="muted">Pick a format, start from a team or from nothing, and PokéLab plays thousands of battles on this computer, changes one thing at a time, keeps only what wins more, and shows you the best team it found.</p>
        </div>
      </div>
    );
  }
  return (
    <Card title="Your trainings" flush>
      <ul className="plainlist">
        {queued.map((t) => (
          <li key={t.id}>
            <div className="listrow">
              <TeamStrip species={[]} />
              <span className="listrow__main">
                <span>{t.kind === "resume" ? "Continue a training" : "New training"}</span>
                <span className="muted small">Starts by itself when the current training pauses or finishes</span>
              </span>
              <span className="chip">Queued · {t.queue || 1}</span>
              <Button variant="ghost" onClick={() => stopTask(t.id)}>Remove</Button>
            </div>
          </li>
        ))}
        {preparing.map((t) => (
          <li key={t.id}>
            <button type="button" className="list-btn listrow" onClick={() => setScreen("training", { task: t.id })}>
              <TeamStrip species={[]} />
              <span className="listrow__main">
                <span>New training</span>
                <span className="muted small">Preparing: reading the format and choosing opponents</span>
              </span>
              <span className="chip chip--info">Preparing…</span>
              <span className="num listrow__wr" />
            </button>
          </li>
        ))}
        {list.slice(0, 8).map((t) => (
          <li key={t.session_id}>
            <button type="button" className="list-btn listrow" onClick={() => setScreen("training", { id: t.session_id })}>
              <TeamStrip species={t.species || []} />
              <span className="listrow__main">
                <span>{t.team_name || (t.format_name ? formatLabel(t.format_name) : t.format)}</span>
                <span className="muted small">{t.team_name ? `${t.format_name ? formatLabel(t.format_name) : t.format} · ` : ""}{t.created_at ? new Date(t.created_at).toLocaleString() : ""}</span>
              </span>
              <IllegalChip kind="training" id={t.session_id} />
              <span className={`chip chip--${t.status === "done" ? "pos" : t.status === "running" ? "info" : "neutral"}`}>
                {t.status === "done" ? "Finished" : t.status === "running" ? "Training…" : t.status === "stale" ? "Interrupted" : "Paused"}
              </span>
              <span className="num listrow__wr">{t.estimate ? pct(t.estimate[0]) : ""}</span>
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}
