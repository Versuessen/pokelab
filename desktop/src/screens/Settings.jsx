import { useEffect, useState } from "react";
import { FolderOpen, RefreshCw, Save } from "lucide-react";
import { api, openPath } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { Button, Card, Field, Input, Segmented, Select } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { useApi } from "../components/lab.jsx";

const POLICY_HINT = "engine[:agent][@key=value]: scripted, foulplay, metamon:Abra, metamon:Kakuna@temperature=0.8";

export default function Settings() {
  const { toast, theme, setTheme, status, refreshStatus } = useApp();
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
      <PageHeader aside="Saved to config/current.yaml in the PokeLab folder" />
      <div className="stack">
        <Card title="Battles" actions={<Button variant="primary" icon={Save} onClick={save}>Save</Button>}>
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
        <Card title="Appearance and app">
          <div className="form-grid">
            <Field label="Theme"><Segmented value={theme} onChange={setTheme} options={[["system", "System"], ["dark", "Dark"], ["light", "Light"]]} /></Field>
            <Field label="Updates"><Button icon={RefreshCw} onClick={() => window.dispatchEvent(new Event("pokelab:check-updates"))}>Check for updates</Button></Field>
            <Field label="Data folder" hint="Teams, results, reports, engines">
              <Button icon={FolderOpen} onClick={() => status && openPath(status.root)}>Open folder</Button></Field>
          </div>
        </Card>
      </div>
    </div>
  );
}
