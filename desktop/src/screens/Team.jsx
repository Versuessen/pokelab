import { useEffect, useState } from "react";
import { Check, ClipboardCopy, FilePlus, Save, ShieldCheck, Star } from "lucide-react";
import { api } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { Button, Card, Chip, Field, Input, Notice, Select } from "../components/ui.jsx";
import { PageHeader } from "../components/Shell.jsx";
import { useApi } from "../components/lab.jsx";

export default function Team() {
  const { toast, refreshStatus } = useApp();
  const teams = useApi("/api/teams");
  const settings = useApi("/api/settings");
  const [path, setPath] = useState(null);
  const [text, setText] = useState("");
  const [dirty, setDirty] = useState(false);
  const [check, setCheck] = useState(null);
  const [cons, setCons] = useState("");
  const [busy, setBusy] = useState(false);
  const [newName, setNewName] = useState("");

  useEffect(() => {
    if (!path && teams.data?.length) setPath((teams.data.find((t) => t.mine) || teams.data[0]).path);
  }, [teams.data, path]);
  useEffect(() => {
    if (!path) return;
    api("GET", `/api/team?path=${encodeURIComponent(path)}`).then((r) => { setText(r.text); setDirty(false); setCheck(null); })
      .catch((e) => toast(e.message, "negative"));
  }, [path, toast]);

  const save = async () => {
    await api("PUT", "/api/team", { path, text });
    setDirty(false);
    toast("Team saved", "positive", 2500);
    teams.reload();
  };
  const validate = async () => {
    setBusy(true);
    try { setCheck(await api("POST", "/api/team/validate", { text, constraints: cons || null })); }
    catch (e) { toast(e.message, "negative"); }
    finally { setBusy(false); }
  };
  const makeMine = async () => {
    await api("PUT", "/api/settings", { team: path });
    toast("This is now your team for training, plans and reviews", "positive");
    teams.reload(); refreshStatus();
  };
  const create = async () => {
    const slug = newName.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    if (!slug) return;
    const fmt = settings.data?.values?.battle_format || "gen9ou";
    const p = `teams/mine/${fmt}/${slug}.txt`;
    await api("PUT", "/api/team", { path: p, text: "Paste a Showdown export here\n" });
    setNewName(""); await teams.reload(); setPath(p);
  };
  const copy = async () => {
    await navigator.clipboard.writeText(check?.export || text);
    toast("Copied in Showdown format: paste it into the teambuilder or pokepast.es", "positive");
  };
  const current = teams.data?.find((t) => t.path === path);

  return (
    <div className="page page--wide">
      <PageHeader aside={current ? `${current.name}${current.mine ? " · my team" : ""}${dirty ? " · unsaved" : ""}` : null} />
      <div className="page-grid page-grid--split">
        <Card title="Teams" sub="Files in the teams folder">
          <div className="stack">
            {(teams.data || []).map((t) => (
              <button key={t.path} type="button" className="list-btn" aria-current={t.path === path} onClick={() => setPath(t.path)}>
                {t.mine && <Star size={12} aria-label="my team" />} {t.name} <span className="muted small">{t.folder}</span>
              </button>
            ))}
            <div className="row">
              <Input small placeholder="New team name" value={newName} onChange={(e) => setNewName(e.target.value)} />
              <Button icon={FilePlus} onClick={create} disabled={!newName.trim()}>New</Button>
            </div>
          </div>
        </Card>
        <div className="stack">
          <Card title="Showdown export" sub="Paste or edit the team exactly as Showdown exports it."
            actions={<div className="actions">
              <Button icon={Save} onClick={save} disabled={!dirty}>Save</Button>
              <Button icon={ClipboardCopy} onClick={copy}>Copy</Button>
              {current && !current.mine && <Button icon={Star} onClick={makeMine}>Use as my team</Button>}
            </div>}>
            <textarea className="input editor" spellCheck={false} value={text}
              onChange={(e) => { setText(e.target.value); setDirty(true); }} aria-label="Team in Showdown format" />
          </Card>
          <Card title="Check" sub="Showdown's own validator, each mon's roles, and an optional rule file."
            actions={<div className="actions">
              <Select aria-label="Rule file" value={cons} onChange={(e) => setCons(e.target.value)}
                options={[["", "No rule file"], ...(settings.data?.constraints || []).map((c) => [c, c.split("/").pop()])]} />
              <Button variant="primary" icon={ShieldCheck} onClick={validate} disabled={busy}>{busy ? "Checking…" : "Check team"}</Button>
            </div>}>
            {!check ? <p className="muted">Not checked yet.</p> : (
              <div className="stack">
                {check.legal ? <Notice tone="info"><Check size={14} /> Legal in {check.format}.</Notice>
                  : <Notice tone="neg">Not legal in {check.format}: {check.problems.join("; ")}</Notice>}
                {cons && (check.violations.length
                  ? <Notice tone="warn">Rule file not satisfied: {check.violations.join("; ")}</Notice>
                  : <Notice tone="info">Satisfies {cons.split("/").pop()}.</Notice>)}
                <div className="table-wrap"><table className="table">
                  <thead><tr><th>Mon</th><th>Item</th><th>Tera</th><th>Roles</th></tr></thead>
                  <tbody>{check.mons.map((m) => (
                    <tr key={m.species}><td>{m.species}</td><td>{m.item || "–"}</td><td>{m.tera || "–"}</td>
                      <td>{m.roles.map((r) => <Chip key={r}>{r.replace(/_/g, " ")}</Chip>)}</td></tr>))}</tbody>
                </table></div>
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
