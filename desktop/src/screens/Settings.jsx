import { useEffect, useState } from "react";
import { FolderOpen, LifeBuoy, RefreshCw, Save, Stethoscope } from "lucide-react";
import { api, backendInfo, openPath } from "../lib/api.js";
import { LIVE, useApp } from "../state/store.jsx";
import { Button, Card, Checkbox, Field, Input, Segmented, Select } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { useApi } from "../components/lab.jsx";
import { useIcons } from "../lib/dex.js";
import { useDiscordSettings } from "../lib/discord.js";

const POLICY_HINT = "engine[:agent][@key=value]: scripted, foulplay, metamon:Abra, metamon:Kakuna@temperature=0.8";

export default function Settings() {
  const { toast, theme, setTheme, status, refreshStatus, expert, setExpert, setup } = useApp();
  const s = useApi("/api/settings");
  const [v, setV] = useState(null);
  useEffect(() => { if (s.data) setV(s.data.values); }, [s.data]);
  if (!v) return <div className="page"><p className="muted">Loading…</p></div>;
  const set = (k) => (e) => setV({ ...v, [k]: e.target ? e.target.value : e });
  const save = async () => {
    try { await api("PUT", "/api/settings", v); toast("Settings saved", "positive", 2500); refreshStatus(); }
    catch (e) { toast(e.message, "negative", 8000); }
  };
  return (
    <div className="page">
      <div className="stack">
        <Card title="Appearance and app">
          <div className="form-grid">
            <Field label="Theme"><Segmented value={theme} onChange={setTheme} options={[["system", "System"], ["dark", "Dark"], ["light", "Light"]]} /></Field>
            <Field label="Updates" hint="PokéLab also checks on every start"><Button icon={RefreshCw} onClick={() => window.dispatchEvent(new Event("pokelab:check-updates"))}>Check for updates</Button></Field>
            <Field label="Data folder" hint="Teams, trainings, reports">
              <Button icon={FolderOpen} disabled={!status?.root} onClick={() => openPath(status.root).catch((e) => toast(`Could not open the folder: ${e?.message || e}`, "negative"))}>Open folder</Button></Field>
            <Field label="Pokémon icons" hint="Showdown's pixel icons, downloaded once and refreshed monthly"><IconStatus /></Field>
            <Field label="Battle simulator" hint="Pokémon Showdown, kept up to date automatically so new formats appear">
              <span className="small">{(setup?.steps || []).find((x) => x.name === "showdown")?.detail || "–"}{setup?.update ? ` · update ${setup.update.commit} ready (applies at next start)` : ""}</span></Field>
          </div>
        </Card>
        <ComputerCard />
        <SecondPcCard />
        <DiscordCard />
        <HelpCard />
        <Card title="Expert tools" sub="The lab's full controls: engines, sessions, game plans, components. Not needed for training.">
          <Checkbox label="Show expert tools in the sidebar" checked={expert} onChange={setExpert} />
        </Card>
        {expert && <>
        <PageHeader aside="Expert settings are saved to config/current.yaml in the PokéLab folder" />
        <Card title="Battles (expert)" actions={<Button variant="primary" icon={Save} onClick={save}>Save</Button>}>
          <div className="form-grid">
            <Field label="Format"><Select value={v.battle_format} onChange={set("battle_format")}
              options={[["gen9ou", "Gen 9 OU"], ["gen9championsou", "Champions OU (Megas)"], ["gen9ubers", "Gen 9 Ubers"], ["gen9uu", "Gen 9 UU"]]} /></Field>
            <Field label="Parallel battles" hint="More is faster; Metamon on both sides needs ~3.5 GB per battle"><Input type="number" min={1} max={16} value={v.workers} onChange={set("workers")} /></Field>
            <Field label="My seat (training)" hint={POLICY_HINT}><Input mono value={v.my_seat} onChange={set("my_seat")} /></Field>
            <Field label="Opponent seat (training)" hint={POLICY_HINT}><Input mono value={v.opp_seat} onChange={set("opp_seat")} /></Field>
          </div>
        </Card>
        <Card title="Humanlike evaluation" sub="Used by Humanlike check, plan data collection and the @humanlike/@pool tier seats.">
          <div className="form-grid">
            <Field label="Opponent pool"><Select value={v.pool || ""} onChange={set("pool")} options={(s.data.pools || []).map((p) => [p, p])} /></Field>
            <Field label="Humanlike pilot (me)" hint="Must sample its moves; ~50% GXE by default"><Input mono value={v.humanlike || ""} onChange={set("humanlike")} /></Field>
            <Field label="Ceiling pilot" hint="The strongest engine you have"><Input mono value={v.ceiling || ""} onChange={set("ceiling")} /></Field>
            <Field label="Objective"><Select value={v.objective || "mean-cvar"} onChange={set("objective")}
              options={[["mean", "Average win rate"], ["mean-cvar", "Average minus worst matchups"], ["worst", "Worst matchups"]]} /></Field>
          </div>
        </Card>
        </>}
      </div>
    </div>
  );
}

/** Cores for battles, notifications, automatic updates: kept by the lab engine. */
export function useAppSettings() {
  const [d, setD] = useState(null);
  useEffect(() => { api("GET", "/api/app-settings").then(setD).catch(() => {}); }, []);
  const save = async (patch) => {
    setD((x) => ({ ...(x || {}), ...patch }));
    try { setD(await api("PUT", "/api/app-settings", patch)); } catch { /* shown on next load */ }
  };
  return [d, save];
}

function ComputerCard() {
  const [d, save] = useAppSettings();
  if (!d) return null;
  const use = d.cores - d.reserve_cores;
  return (
    <Card title="Training and this computer" sub="Battles run on this computer's processor cores. Leaving some free keeps the computer responsive while a training runs.">
      <div className="form-grid">
        <Field label={`Cores for battles: ${use} of ${d.cores}`} hint={`${d.reserve_cores} left free for everything else. Applies to trainings started or continued from now on.`}>
          <input type="range" min={1} max={d.cores} step={1} value={use} aria-label="Cores for battles"
            onChange={(e) => save({ reserve_cores: d.cores - Number(e.target.value) })} style={{ width: "100%" }} />
        </Field>
        <Field label="More than one training" hint="A second training waits in a queue and starts by itself when the first pauses or finishes.">
          <span className="small muted">Always on</span>
        </Field>
        <Field label="Notifications" hint="When a training finishes or stops with an error, also while PokéLab is in the background">
          <Checkbox label="Tell me when a training ends" checked={d.notify !== false} onChange={(v) => save({ notify: v })} />
        </Field>
        <Field label="Updates" hint="Downloaded in the background and installed when no training is battling">
          <Checkbox label="Install updates automatically" checked={d.auto_update !== false} onChange={(v) => save({ auto_update: v })} />
        </Field>
      </div>
    </Card>
  );
}

/** Second PC on the home network: help another PC, or use one for battles. */
function SecondPcCard() {
  const { toast } = useApp();
  const [d, setD] = useState(null);
  const [host, setHost] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api("GET", "/api/helper").then(setD).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, []);
  if (!d) return null;
  const here = d.here || {};
  const toggle = async (on) => {
    try { setD(await api("PUT", "/api/helper", { on })); } catch (e) { toast(e.message, "negative", 8000); }
  };
  const add = async () => {
    setBusy(true);
    try { setD(await api("POST", "/api/helper/remote", { host, code })); setHost(""); setCode(""); toast("Connected: trainings now also use that PC", "positive"); }
    catch (e) { toast(e.message, "negative", 9000); }
    finally { setBusy(false); }
  };
  const remove = async (h) => { try { setD(await api("DELETE", "/api/helper/remote", { host: h })); } catch (e) { toast(e.message, "negative"); } };
  return (
    <Card title="Second PC" sub="Another computer on your home network can play battles for your trainings. Both PCs need PokéLab with the same simulator version. Off unless you switch it on; nothing leaves your network.">
      <div className="stack">
        <div>
          <Checkbox label="Let another PC use this computer for battles" checked={!!here.on} onChange={toggle} />
          {here.on && (
            <div className="pairing">
              <div><span className="muted small">Pairing code</span><div className="pairing__code mono">{here.code}</div></div>
              <div><span className="muted small">Address of this PC</span><div className="mono">{(here.addresses || []).join(", ") || "–"}</div></div>
              <div><span className="muted small">Played for the other PC</span><div>{here.battles || 0} battles{here.busy ? " · playing now" : ""}</div></div>
            </div>
          )}
          {here.on && <p className="muted small">Enter the address and code on the other PC under Settings · Second PC. On Windows, allow PokéLab on private networks if the firewall asks. Switch this off when you are done; switching it on again makes a new code.</p>}
        </div>
        <div>
          <p className="small" style={{ margin: "4px 0" }}><b>Use another PC for battles</b></p>
          {(d.remotes || []).map((r) => (
            <div key={r.host} className="listrow" style={{ padding: "6px 0" }}>
              <span className={`chip${r.ok ? " chip--pos" : " chip--warn"}`}>{r.ok ? "Ready" : "Not used"}</span>
              <span className="listrow__main"><span className="mono">{r.host}</span><span className="muted small">{r.detail}</span></span>
              <Button variant="ghost" onClick={() => remove(r.host)}>Remove</Button>
            </div>
          ))}
          <div className="pairing__form">
            <Input placeholder="192.168.1.20" value={host} onChange={(e) => setHost(e.target.value)} aria-label="Address of the other PC" />
            <Input placeholder="ABCD-EFGH" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} aria-label="Pairing code" />
            <Button disabled={busy || !host.trim() || code.replace(/[^A-Z0-9]/g, "").length < 8} onClick={add}>{busy ? "Connecting…" : "Connect"}</Button>
          </div>
        </div>
      </div>
    </Card>
  );
}

/** Self-check (a checklist and a real test battle) and a support file for asking for help. */
function HelpCard() {
  const { startTask, tasks, toast } = useApp();
  const [taskId, setTaskId] = useState(null);
  const [busy, setBusy] = useState(false);
  const t = taskId ? tasks[taskId] : null;
  const checks = (t?.lines || []).map(([, l]) => /^\[check\] (ok|warn|fail)\|([^|]*)\|(.*)$/.exec(l)).filter(Boolean);
  const summary = (t?.lines || []).map(([, l]) => l).find((l) => l.startsWith("[selfcheck] done"));
  const run = async () => {
    try { const x = await startTask("selfcheck", {}); setTaskId(x.id); } catch (e) { toast(e.message, "negative"); }
  };
  const support = async () => {
    setBusy(true);
    try {
      let backend = null;
      try { backend = await backendInfo(); } catch { /* browser mode */ }
      const r = await api("POST", "/api/support-file", { backend, ui: navigator.userAgent, screen: localStorage.getItem("pokelab.screen") });
      toast(`Support file saved: ${r.name} (in the exports folder). It has logs and settings, no teams.`, "positive", 9000);
      openPath(r.folder).catch(() => {});
    } catch (e) { toast(`The support file could not be made: ${e.message}`, "negative", 8000); }
    finally { setBusy(false); }
  };
  const live = t && LIVE.includes(t.status);
  return (
    <Card title="Help and troubleshooting" sub="The self-check looks at every part PokéLab needs and plays one test battle. The support file collects logs and settings to send along when asking for help.">
      <div className="actions">
        <Button icon={Stethoscope} disabled={live} onClick={run}>{live ? "Checking…" : "Run self-check"}</Button>
        <Button icon={LifeBuoy} disabled={busy} onClick={support}>{busy ? "Collecting…" : "Create support file"}</Button>
      </div>
      {checks.length > 0 && (
        <ul className="checklist">
          {checks.map((m, i) => (
            <li key={i} className={`checklist__item checklist__item--${m[1]}`}>
              <span className="checklist__mark" aria-label={m[1]}>{m[1] === "ok" ? "✓" : m[1] === "warn" ? "!" : "✕"}</span>
              <span className="checklist__name">{m[2]}</span>
              <span className="muted small">{m[3]}</span>
            </li>
          ))}
        </ul>
      )}
      {summary && <p className="small" style={{ marginTop: 8 }}><b>{summary.replace("[selfcheck] done", "Self-check done")}</b></p>}
      {t && t.status === "failed" && !summary && <p className="small">The self-check stopped early: {(t.lines || []).slice(-2).map((l) => l[1]).join(" ")}</p>}
    </Card>
  );
}

function DiscordCard() {
  const [d, setD] = useDiscordSettings();
  return (
    <Card title="Discord status" sub="Shows what you are doing in PokéLab on your Discord profile, like a game does. Sent to the Discord app on this computer only, while it is running.">
      <div className="stack">
        <Checkbox label="Show my PokéLab activity on Discord" checked={d.on} onChange={(on) => setD({ on })} />
        <Field label="Show" hint={d.privacy === "format" ? "e.g. Training · Champions VGC Reg M-D, without Pokémon" : "e.g. Training Incineroar Fake Out Pivot, with its artwork"}>
          <Segmented value={d.privacy} onChange={(privacy) => setD({ privacy })}
            options={[["team", "Team name and Pokémon"], ["format", "Only the format"]]} />
        </Field>
      </div>
    </Card>
  );
}

function IconStatus() {
  const { sheet, error, downloading } = useIcons();
  const [asked, setAsked] = useState(false);
  if (sheet) return <span className="small">Ready</span>;
  const retry = () => { setAsked(true); setTimeout(() => setAsked(false), 10000); api("POST", "/api/icons/retry").catch(() => {}); };
  return (
    <span className="small">
      {downloading || asked ? "Downloading…" : error ? <>Not downloaded yet ({error}). </> : "Not downloaded yet. "}
      {!downloading && !asked && <button type="button" className="linkbtn" onClick={retry}>Try again</button>}
    </span>
  );
}
