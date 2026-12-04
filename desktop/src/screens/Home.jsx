import { FlaskConical, Map, Play, ShieldCheck, Wrench } from "lucide-react";
import { useApp } from "../state/store.jsx";
import { Button, Card, Notice } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { useApi } from "../components/lab.jsx";

const MODE = { optimize: "Optimize", build: "Build", novel: "Explore", humanize: "Humanlike check",
  confirm: "Confirm", ablate: "Ablation", collect: "Plan data" };

export default function Home() {
  const { status, setScreen, running } = useApp();
  const sessions = useApi("/api/sessions", [running.length]);
  const plan = useApi("/api/plan");
  const missing = (status?.components || []).filter((c) => c.required && !c.installed);
  const recent = (sessions.data || []).slice(0, 6);
  return (
    <div className="page">
      <PageHeader aside={status ? `${status.format} · v${status.version}` : null} />
      <div className="stack">
        {missing.length > 0 && (
          <Notice tone="warn">
            PokeLab needs {missing.map((c) => c.title).join(" and ")} before it can run battles.{" "}
            <Button variant="primary" icon={Wrench} onClick={() => setScreen("setup")}>Open Setup</Button>
          </Notice>
        )}
        <div className="grid grid--kpi">
          <Card title="Improve my team" sub="Changes one thing at a time and keeps it only when fresh battles confirm it.">
            <Button variant="primary" icon={Play} onClick={() => setScreen("train", { mode: "optimize" })}>Optimize</Button>
          </Card>
          <Card title="Build from rules" sub="Must-include mons, bans, roles: get several distinct legal teams with intervals.">
            <Button icon={Play} onClick={() => setScreen("train", { mode: "build" })}>Build teams</Button>
          </Card>
          <Card title="Will it work for me?" sub="Plays finalists with a mid-ladder pilot and with the strongest engine.">
            <Button icon={ShieldCheck} onClick={() => setScreen("sessions")}>Pick finalists</Button>
          </Card>
          <Card title="How do I play it?" sub={plan.data?.built ? `Plan built ${plan.data.built_at} from ${plan.data.data.battles} battles` : "No game plan for your team yet."}>
            <Button icon={Map} onClick={() => setScreen("plan")}>{plan.data?.built ? "Open game plan" : "Build game plan"}</Button>
          </Card>
        </div>
        <Card title="Recent results" actions={<Button variant="ghost" icon={FlaskConical} onClick={() => setScreen("sessions")}>All results</Button>}>
          {recent.length === 0 ? <p className="muted">No sessions yet. Start one from Train.</p> : (
            <div className="table-wrap"><table className="table">
              <thead><tr><th>Session</th><th>Kind</th><th>Status</th><th className="num">Battles</th><th className="num">Time</th></tr></thead>
              <tbody>{recent.map((s) => (
                <tr key={s.session_id} className="row-link" onClick={() => setScreen("sessions", { id: s.session_id })} style={{ cursor: "pointer" }}>
                  <td className="mono small">{s.name || s.session_id}</td><td>{MODE[s.mode] || s.mode}</td><td>{s.status}</td>
                  <td className="num">{s.n}</td><td className="num">{Math.round((s.used_s || 0) / 60)} min</td>
                </tr>))}</tbody>
            </table></div>
          )}
        </Card>
      </div>
    </div>
  );
}
