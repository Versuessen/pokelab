import { useState } from "react";
import { ExternalLink, Hammer, Map, Printer, Search } from "lucide-react";
import { api, openPath } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { Button, Card, Field, Input, Notice, Select } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { BUDGETS, ReportFrame, TaskLog, TeamSelect, useApi, useLatestTask } from "../components/lab.jsx";

export default function Plan() {
  const { startTask, toast, running } = useApp();
  const [team, setTeam] = useState("");
  const plan = useApi(`/api/plan${team ? `?team=${encodeURIComponent(team)}` : ""}`, [team, running.length]);
  const buildTask = useLatestTask("plan");
  const collectTask = useLatestTask("collect");
  const [six, setSix] = useState("");
  const [vs, setVs] = useState(null);
  const [budget, setBudget] = useState("2h");
  const p = plan.data;
  const lookup = async () => {
    try { setVs(await api("GET", `/api/plan/vs?six=${encodeURIComponent(six)}${team ? `&team=${encodeURIComponent(team)}` : ""}`)); }
    catch (e) { toast(e.message, "negative"); }
  };
  const run = (kind, extra = {}) => startTask(kind, { team: team || null, ...extra }).catch((e) => toast(e.message, "negative"));
  return (
    <div className="page page--wide">
      <PageHeader aside={p?.built ? `${p.data.battles} battles · ${p.survivors} rules (q ≤ ${p.rules.q})` : "not built yet"} />
      <div className="stack">
        <Card title="Team" actions={<div className="actions">
          <Button variant="primary" icon={Hammer} onClick={() => run("plan")} disabled={buildTask?.status === "running"}>{p?.built ? "Rebuild plan" : "Build plan"}</Button>
          {p?.reports?.plan && <Button icon={ExternalLink} onClick={() => openPath(p.reports.plan)}>Open in browser</Button>}
          {p?.reports?.cheatsheet && <Button icon={Printer} onClick={() => openPath(p.reports.cheatsheet)}>Cheat sheet (print)</Button>}
        </div>}>
          <div className="form-grid">
            <Field label="Team"><TeamSelect value={team} onChange={setTeam} /></Field>
            {p?.built && <Field label="Data"><span className="small">{p.data.label}</span></Field>}
          </div>
          {p?.built && !p.data.label.startsWith("humanlike") && (
            <Notice tone="info">Most of these battles were piloted by bots. For a plan learned from humanlike play, collect battles with the humanlike pilot (400+ switches the plan over automatically).
              <span className="actions" style={{ marginTop: 8 }}>
                <Select aria-label="Collection time" style={{ maxWidth: 180 }} value={budget} onChange={(e) => setBudget(e.target.value)} options={BUDGETS} />
                <Button onClick={() => run("collect", { budget })} disabled={collectTask?.status === "running"}>Collect humanlike battles</Button>
              </span>
            </Notice>
          )}
        </Card>
        {buildTask && buildTask.status !== "done" && <Card title="Building"><TaskLog task={buildTask} height={180} /></Card>}
        {collectTask && collectTask.status === "running" && <Card title="Collecting"><TaskLog task={collectTask} height={160} /></Card>}

        <Card title="Matchup lookup" sub="Type the six species from team preview (commas or a pasted team). Offline: reads your plan only.">
          <div className="row">
            <Input value={six} onChange={(e) => setSix(e.target.value)} placeholder="Great Tusk, Gholdengo, Kingambit, Dragapult, Iron Valiant, Zamazenta"
              onKeyDown={(e) => e.key === "Enter" && lookup()} style={{ flex: 1 }} />
            <Button icon={Search} onClick={lookup} disabled={!p?.built || !six.trim()}>Look up</Button>
          </div>
          {vs && <pre className="pre-block" style={{ marginTop: 12 }}>{vs.text}</pre>}
        </Card>

        {p?.built ? <Card title="Game plan" flush><ReportFrame path={p.reports.plan} height={900} title="Game plan" /></Card>
          : <Card><p className="muted"><Map size={14} /> No plan yet. Build one: it reads every logged battle of this team.</p></Card>}
      </div>
    </div>
  );
}
