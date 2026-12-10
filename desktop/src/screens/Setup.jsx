import { CheckCircle2, Circle, Download, MinusCircle } from "lucide-react";
import { useEffect } from "react";
import { useApp } from "../state/store.jsx";
import { Button, Card, Notice } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { TaskLog, useLatestTask } from "../components/lab.jsx";

export default function Setup() {
  const { status, refreshStatus, startTask, toast, running, backend } = useApp();
  useEffect(() => { refreshStatus(); }, [running.length, refreshStatus]);
  const comps = status?.components || [];
  const install = (name) => startTask("component", { name }).catch((e) => toast(e.message, "negative", 9000));
  const fieldTask = useLatestTask("build-field");
  return (
    <div className="page">
      <PageHeader aside={status ? `PokéLab folder: ${status.root}` : null} />
      <div className="stack">
        <Card title="Components" sub="Installed into the PokéLab folder only; nothing system-wide. Required ones first.">
          {comps.map((c) => <ComponentRow key={c.name} c={c} onInstall={() => install(c.name)} />)}
          {!comps.length && <p className="muted">Waiting for the lab to start…</p>}
        </Card>
        <Card title="Opponent field" sub="Downloads current usage statistics and sample teams, then builds the weighted set of opponent teams (needs internet once a month)."
          actions={<Button icon={Download} onClick={() => startTask("build-field")}>Build field</Button>}>
          {fieldTask && <TaskLog task={fieldTask} height={200} />}
        </Card>
        <Card title="Lab engine" sub="The local Python process this window talks to.">
          <dl className="kv">
            <dt>Status</dt><dd>{backend.phase}</dd>
            <dt>Version</dt><dd>{status?.version}</dd>
            <dt>Python</dt><dd>{status?.python}</dd>
            <dt>Folder</dt><dd className="mono small">{status?.root}</dd>
          </dl>
          {backend.error && <Notice tone="neg">{backend.error}</Notice>}
          {backend.log?.length > 0 && <pre className="pre-block" style={{ marginTop: 12, maxHeight: 220 }}>{backend.log.slice(-40).join("\n")}</pre>}
        </Card>
      </div>
    </div>
  );
}

function ComponentRow({ c, onInstall }) {
  const task = useLatestTask("component");
  const mine = task && task.argv?.includes(c.name) ? task : null;
  const Icon = c.installed ? CheckCircle2 : c.available ? Circle : MinusCircle;
  return (
    <div className="component-row">
      <Icon size={18} aria-label={c.installed ? "installed" : "not installed"} style={{ color: c.installed ? "var(--positive, #3fb950)" : "var(--text-3)" }} />
      <div>
        <div>{c.title} {c.required && <span className="chip">required</span>}</div>
        <div className="muted small mono">{c.detail}</div>
        {c.note && <div className="small" style={{ marginTop: 4 }}>{c.note}</div>}
        {mine && mine.status !== "done" && <div style={{ marginTop: 8 }}><TaskLog task={mine} height={180} /></div>}
      </div>
      <div>{!c.installed && c.available && <Button variant={c.required ? "primary" : "secondary"} icon={Download}
        onClick={onInstall} disabled={mine?.status === "running"}>{mine?.status === "running" ? "Installing…" : "Install"}</Button>}</div>
    </div>
  );
}
