import { useState } from "react";
import { useApp } from "../state/store.jsx";
import { Card } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { TaskLog } from "../components/lab.jsx";

/** Everything the app has run in this launch, with its full output. */
export default function Activity() {
  const { tasks, running } = useApp();
  const list = Object.values(tasks).sort((a, b) => b.started - a.started);
  const [open, setOpen] = useState(null);
  const sel = list.find((t) => t.id === open) || list[0];
  return (
    <div className="page page--wide">
      <PageHeader aside={`${running.length} running · ${list.length} this launch`} />
      {list.length === 0 ? <Card><p className="muted">Nothing has run yet. Training, plans, reviews and installs appear here with their full output.</p></Card> : (
        <div className="page-grid page-grid--split">
          <Card title="Tasks">
            {list.map((t) => (
              <button key={t.id} type="button" className="list-btn" aria-current={sel?.id === t.id} onClick={() => setOpen(t.id)}>
                <div>{t.title} <span className="muted small">· {t.status}</span></div>
                <div className="muted small">{new Date(t.started * 1000).toLocaleTimeString()}</div>
              </button>
            ))}
          </Card>
          <Card title={sel?.title}><TaskLog task={sel} height={620} /></Card>
        </div>
      )}
    </div>
  );
}
