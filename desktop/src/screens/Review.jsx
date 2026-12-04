import { useState } from "react";
import { FileUp, PlayCircle } from "lucide-react";
import { pickFile } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { Button, Card, Checkbox, Field, Input, Notice } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { ReportFrame, TaskLog, TeamSelect, useLatestTask } from "../components/lab.jsx";

export default function Review() {
  const { startTask, toast } = useApp();
  const [source, setSource] = useState("");
  const [player, setPlayer] = useState("");
  const [team, setTeam] = useState("");
  const [engine, setEngine] = useState(true);
  const task = useLatestTask("review");
  const report = task?.status === "done" ? (task.outputs || []).find((o) => o.endsWith(".md")) : null;
  const start = () => startTask("review", { source, player: player || null, team: team || null, no_engine: !engine })
    .catch((e) => toast(e.message, "negative", 9000));
  const browse = async () => { const f = await pickFile([{ name: "Replay or log", extensions: ["json", "html", "log"] }]); if (f) setSource(f); };
  return (
    <div className="page">
      <PageHeader aside="Finished games only" />
      <div className="stack">
        <Card title="Review one of your games" sub="Where the game left your plan, and the turns where the strongest local engine disagreed most.">
          <div className="form-grid">
            <Field label="Replay" hint="https://replay.pokemonshowdown.com/… or a saved replay / log file">
              <div className="row"><Input value={source} onChange={(e) => setSource(e.target.value)} placeholder="https://replay.pokemonshowdown.com/gen9ou-…" style={{ flex: 1 }} />
                <Button icon={FileUp} onClick={browse}>File…</Button></div>
            </Field>
            <Field label="Your name in the replay" hint="Optional: found from your team otherwise"><Input value={player} onChange={(e) => setPlayer(e.target.value)} /></Field>
            <Field label="Plan of team"><TeamSelect value={team} onChange={setTeam} /></Field>
          </div>
          <Checkbox label="Engine pass (needs Metamon; about a minute)" checked={engine} onChange={setEngine} />
          <Notice tone="info">Live battles are refused: only replays of finished games are read, and nothing connects to a game in progress.</Notice>
          <div className="actions" style={{ marginTop: 12 }}>
            <Button variant="primary" icon={PlayCircle} onClick={start} disabled={!source.trim() || task?.status === "running"}>Review</Button>
          </div>
        </Card>
        {task && task.status !== "done" && <Card title="Progress"><TaskLog task={task} /></Card>}
        {report && <Card title="Review" flush><ReportFrame path={report.replace(/\.md$/, ".html")} height={760} /></Card>}
      </div>
    </div>
  );
}
