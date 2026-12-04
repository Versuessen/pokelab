import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { api } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { Button, Card, Field, Input, Notice, Segmented, Select } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { BUDGETS, TaskLog, TeamSelect, useApi, useLatestTask } from "../components/lab.jsx";

const MODES = [
  ["optimize", "Optimize my team"],
  ["build", "Build from rules"],
  ["novel", "Explore new teams"],
];
const ABOUT = {
  optimize: "Tries one change at a time (moves, items, Tera, spreads, at most two species swaps), worst-performing slot first. A change is kept only when a paired test on fresh battles says it is better.",
  build: "Generates legal teams that satisfy a rule file (must-include, bans, roles, archetype), plays them in rounds, and reports several distinct teams. Their win rates come from fresh battles only.",
  novel: "Like Build, but searches off-meta teams and reports how unexpected each is on the ladder.",
};

export default function Train() {
  const { params, startTask, setScreen, toast, status } = useApp();
  const settings = useApi("/api/settings");
  const [mode, setMode] = useState(params.mode || "optimize");
  const [team, setTeam] = useState("");
  const [cons, setCons] = useState("");
  const [consText, setConsText] = useState("");
  const [budget, setBudget] = useState("1h");
  const [name, setName] = useState("");
  const task = useLatestTask("train");

  useEffect(() => { if (params.mode) setMode(params.mode); }, [params.mode]);
  useEffect(() => {
    if (!cons && settings.data?.constraints?.length) setCons(settings.data.constraints[0]);
  }, [settings.data, cons]);
  useEffect(() => {
    if (!cons) return;
    api("GET", `/api/constraints?path=${encodeURIComponent(cons)}`).then((r) => setConsText(r.text)).catch(() => {});
  }, [cons]);
  useEffect(() => { if (task?.session && task.status === "running") setScreen("sessions", { id: task.session }); },
    [task?.session]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    try {
      if (mode === "build" && cons) await api("PUT", "/api/constraints", { path: cons, text: consText });
      await startTask("train", { mode, team: mode === "optimize" ? team || null : null,
        constraints: mode !== "optimize" ? cons || null : null, budget, name: name || null });
      toast("Session started; it keeps running if you switch screens", "positive");
    } catch (e) { toast(e.message, "negative", 9000); }
  };
  const noServer = (status?.components || []).some((c) => c.required && !c.installed);

  return (
    <div className="page">
      <PageHeader aside="Sessions save as they go: stop any time and resume later" />
      <div className="stack">
        <Segmented label="What to do" value={mode} onChange={setMode} options={MODES} />
        <Card title={MODES.find((m) => m[0] === mode)[1]} sub={ABOUT[mode]}>
          <div className="form-grid">
            {mode === "optimize" && <Field label="Team"><TeamSelect value={team} onChange={setTeam} /></Field>}
            {mode !== "optimize" && (
              <Field label="Rule file" hint="config/constraints — edit below; saved when you start">
                <Select value={cons} onChange={(e) => setCons(e.target.value)}
                  options={[["", "No rules"], ...(settings.data?.constraints || []).map((c) => [c, c.split("/").pop()])]} />
              </Field>
            )}
            <Field label="Time budget" hint="Battle time on this computer. Resume adds more.">
              <Select value={budget} onChange={(e) => setBudget(e.target.value)} options={BUDGETS} />
            </Field>
            <Field label="Name (optional)"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. rain test" /></Field>
          </div>
          {mode !== "optimize" && cons && (
            <Field label="Rules (YAML)" hint="must_include, banned, archetype, roles, max_low_usage, tera, lock">
              <textarea className="input editor" style={{ minHeight: 220 }} spellCheck={false} value={consText} onChange={(e) => setConsText(e.target.value)} />
            </Field>
          )}
          {noServer && <Notice tone="warn">Install the required components in Setup first.</Notice>}
          <div className="actions" style={{ marginTop: 12 }}>
            <Button variant="primary" icon={Play} onClick={start} disabled={noServer || (task && task.status === "running")}>Start</Button>
            <span className="muted small">Seats: {settings.data?.values?.my_seat} vs {settings.data?.values?.opp_seat} (change in Settings)</span>
          </div>
        </Card>
        {task && <Card title="Latest training run"><TaskLog task={task} /></Card>}
      </div>
    </div>
  );
}
