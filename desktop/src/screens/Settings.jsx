import { useEffect, useState } from "react";
import { FolderOpen, RefreshCw, Save } from "lucide-react";
import { api, openPath } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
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
            <Field label="Updates" hint="PokeLab also checks on every start"><Button icon={RefreshCw} onClick={() => window.dispatchEvent(new Event("pokelab:check-updates"))}>Check for updates</Button></Field>
            <Field label="Data folder" hint="Teams, trainings, reports">
              <Button icon={FolderOpen} disabled={!status?.root} onClick={() => openPath(status.root).catch((e) => toast(`Could not open the folder: ${e?.message || e}`, "negative"))}>Open folder</Button></Field>
            <Field label="Pokémon icons" hint="Showdown's pixel icons, downloaded once and refreshed monthly"><IconStatus /></Field>
            <Field label="Battle simulator" hint="Pokémon Showdown, kept up to date automatically so new formats appear">
              <span className="small">{(setup?.steps || []).find((x) => x.name === "showdown")?.detail || "–"}{setup?.update ? ` · update ${setup.update.commit} ready (applies at next start)` : ""}</span></Field>
          </div>
        </Card>
        <DiscordCard />
        <Card title="Expert tools" sub="The lab's full controls: engines, sessions, game plans, components. Not needed for training.">
          <Checkbox label="Show expert tools in the sidebar" checked={expert} onChange={setExpert} />
        </Card>
        {expert && <>
        <PageHeader aside="Expert settings are saved to config/current.yaml in the PokeLab folder" />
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

function DiscordCard() {
  const [d, setD] = useDiscordSettings();
  return (
    <Card title="Discord status" sub="Shows what you are doing in PokeLab on your Discord profile, like a game does. Sent to the Discord app on this computer only, while it is running.">
      <div className="stack">
        <Checkbox label="Show my PokeLab activity on Discord" checked={d.on} onChange={(on) => setD({ on })} />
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
