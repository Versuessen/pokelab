import { useEffect, useState } from "react";
import { Play, Plus, Save, Trash2 } from "lucide-react";
import { api } from "../lib/api.js";
import { emptyTeam, formatLabel } from "../lib/dex.js";
import { useApp } from "../state/store.jsx";
import { FormatPicker } from "../components/FormatPicker.jsx";
import { TeamEditor } from "../components/TeamEditor.jsx";
import { TeamStrip } from "../components/poke.jsx";
import { Button, Card, Dialog, EmptyState, Input } from "../components/ui.jsx";

/** Teams the user saved: build one from scratch, edit, or send it to training. */
export default function Teams() {
  const { setScreen, setDraft, draft, toast } = useApp();
  const [teams, setTeams] = useState(null);
  const [edit, setEdit] = useState(null);
  const [pickFmt, setPickFmt] = useState(false);
  const load = () => api("GET", "/api/myteams").then(setTeams).catch(() => setTeams([]));
  useEffect(() => { load(); }, []);

  const save = async () => {
    const t = await api("PUT", "/api/myteams", edit);
    setEdit({ ...edit, id: t.id });
    toast("Team saved", "positive");
    load();
  };
  const train = (t) => {
    setDraft({ ...(draft || {}), format: t.format, team: (t.sets || []).concat(emptyTeam()).slice(0, 6), locks: t.locks || {}, opponents: { kind: "meta", keys: [] }, time: (draft || {}).time || "done" });
    setScreen("home");
  };
  const del = async (t) => { await api("DELETE", `/api/myteams/${t.id}`); load(); };

  if (edit) {
    return (
      <div className="page">
        <Card title={edit.id ? "Edit team" : "New team"} actions={<Button variant="ghost" onClick={() => { setEdit(null); load(); }}>Back to my teams</Button>}>
          <div className="field-row">
            <span className="field-row__label">Name</span>
            <Input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} aria-label="Team name" style={{ maxWidth: 360 }} />
          </div>
          <div className="field-row">
            <span className="field-row__label">Format</span>
            <span>{formatLabel(edit.formatName || edit.format)}</span>
          </div>
          <TeamEditor format={edit.format} team={edit.sets} setTeam={(f) => setEdit((e) => ({ ...e, sets: typeof f === "function" ? f(e.sets) : f }))}
            locks={edit.locks || {}} setLocks={(f) => setEdit((e) => ({ ...e, locks: typeof f === "function" ? f(e.locks || {}) : f }))} />
          <div className="actions" style={{ marginTop: 14 }}>
            <Button variant="primary" icon={Save} onClick={save}>Save</Button>
            <Button icon={Play} onClick={() => train(edit)}>Train this team</Button>
          </div>
        </Card>
      </div>
    );
  }

  return (
    <div className="page">
      <Card title="My teams" actions={<Button variant="primary" icon={Plus} onClick={() => setPickFmt(true)}>New team</Button>} flush>
        {teams && !teams.length ? (
          <EmptyState title="No saved teams yet" center>Build a team here, or save one from the library or from a finished training.</EmptyState>
        ) : (
          <ul className="plainlist">
            {(teams || []).map((t) => (
              <li key={t.id} className="listrow listrow--actions">
                <button type="button" className="list-btn listrow" onClick={() => setEdit({ ...t, sets: (t.sets || []).concat(emptyTeam()).slice(0, 6) })}>
                  <TeamStrip species={(t.sets || []).filter(Boolean).map((s) => s.species)} />
                  <span className="listrow__main"><span>{t.name}</span><span className="muted small">{t.format}</span></span>
                </button>
                <Button variant="ghost" icon={Play} onClick={() => train(t)}>Train</Button>
                <Button variant="ghost" icon={Trash2} aria-label={`Delete ${t.name}`} onClick={() => del(t)} />
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Dialog open={pickFmt} onClose={() => setPickFmt(false)} wide title="Which format is the team for?" className="dialog--tall">
        <FormatPicker value={null} onChange={(f) => { setPickFmt(false); setEdit({ name: "My team", format: f, sets: emptyTeam(), locks: {} }); }} />
      </Dialog>
    </div>
  );
}
