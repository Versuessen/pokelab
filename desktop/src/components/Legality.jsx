import { createContext, createElement, useCallback, useContext, useEffect, useState } from "react";
import { ShieldAlert, Wrench } from "lucide-react";
import { api } from "../lib/api.js";
import { useDiscord } from "../lib/discord.js";
import { useApp } from "../state/store.jsx";
import { formatLabel } from "../lib/dex.js";
import { TeamStrip } from "./poke.jsx";
import { Button, Dialog, Notice } from "./ui.jsx";

// Regulation watch: which saved and trained teams are no longer legal in their
// format (after a Showdown update). One shared poll for the whole window.
const Ctx = createContext({ byKey: {}, notice: [], illegal: [], reload: () => {} });
export const useLegality = () => useContext(Ctx);

export function LegalityProvider({ ready, children }) {
  const [v, setV] = useState({ byKey: {}, notice: [], illegal: [], checking: false });
  const reload = useCallback(() => {
    api("GET", "/api/legality").then((d) => {
      const illegal = Array.isArray(d?.illegal) ? d.illegal : [];
      setV({ illegal, notice: Array.isArray(d?.notice) ? d.notice : [], checking: !!d?.checking,
        byKey: Object.fromEntries(illegal.map((x) => [`${x.kind}:${x.id}`, x])) });
    }).catch(() => {});
  }, []);
  useEffect(() => {
    if (!ready) return;
    reload();
    const iv = setInterval(reload, v.checking ? 5000 : 120_000);
    return () => clearInterval(iv);
  }, [ready, reload, v.checking]);
  return createElement(Ctx.Provider, { value: { ...v, reload } }, children);
}

/** "Not legal" chip for a team or training row. */
export function IllegalChip({ kind, id }) {
  const { byKey } = useLegality();
  const x = byKey[`${kind}:${id}`];
  if (!x) return null;
  return <span className="chip chip--neg" title={(x.problems || []).join("\n")}>Not legal</span>;
}

/** Repair one team: a legal copy is saved in My teams; the result dialog offers to train it. */
export function useRepair() {
  const { toast, setDraft, setScreen } = useApp();
  const { reload } = useLegality();
  const [state, setState] = useState(null);       // {busy} | {result, item}
  useDiscord(state ? { kind: "repair" } : null);
  const repair = async (item) => {
    setState({ busy: `${item.kind}:${item.id}` });
    try {
      const r = await api("POST", "/api/legality/repair", { kind: item.kind, id: item.id });
      setState({ result: r, item });
      reload();
    } catch (e) {
      setState(null);
      toast(`Could not repair ${item.name}: ${e.message}`, "negative", 9000);
    }
  };
  const train = () => {
    const t = state?.result?.team;
    if (!t) return;
    const team = [...(t.sets || []), null, null, null, null, null, null].slice(0, 6);
    setDraft((d) => ({ ...(d || {}), format: t.format, team, locks: {} }));
    setState(null);
    setScreen("home");
  };
  const dialog = (
    <Dialog open={!!state?.result} onClose={() => setState(null)} title="Saved a legal copy"
      footer={<>
        <Button onClick={() => { setState(null); setScreen("teams"); }}>Open My teams</Button>
        <Button variant="primary" onClick={train}>Train this team</Button>
      </>}>
      {state?.result && (
        <>
          <p>“{state.result.team.name}” is in My teams. The original was not changed.</p>
          <TeamStrip species={(state.result.team.sets || []).map((s) => s?.species).filter(Boolean)} />
          <ul className="plainlist small" style={{ marginTop: 10 }}>
            {(state.result.changes || []).map((c, i) => <li key={i}>{c}</li>)}
          </ul>
          <p className="muted small">The changes only make the team legal; training it again finds the best replacements.</p>
        </>
      )}
    </Dialog>
  );
  return { repair, busy: state?.busy, dialog };
}

/** Notice on the Train screen: teams that became illegal, with Repair and Dismiss. */
export function LegalityNotice() {
  const { notice, reload } = useLegality();
  const { repair, busy, dialog } = useRepair();
  if (!notice.length) return dialog;
  const dismiss = (x) => api("POST", "/api/legality/dismiss", { kind: x.kind, id: x.id }).then(reload).catch(() => {});
  return (
    <>
      <Notice tone="warn">
        <div className="legal">
          <p className="legal__head"><ShieldAlert size={16} strokeWidth={1.5} aria-hidden="true" />
            <b>{notice.length === 1 ? "One of your teams is" : `${notice.length} of your teams are`} not legal in {notice.length === 1 ? "its format" : "their formats"} any more.</b>
          </p>
          <p className="small">Showdown changed the rules (a new regulation or a ban). Repair saves a legal copy in My teams; the original stays as it is.</p>
          <ul className="plainlist">
            {notice.slice(0, 6).map((x) => (
              <li key={`${x.kind}:${x.id}`} className="legal__row">
                <span className="legal__what">
                  <b>{x.kind === "training" ? `Trained team · ${formatLabel(x.format_name || x.format)}` : x.name}</b>
                  {x.kind !== "training" && <span className="muted small">{formatLabel(x.format_name || x.format)}</span>}
                  <span className="small legal__why">{(x.problems || [])[0]}{x.problems?.length > 1 ? ` (+${x.problems.length - 1} more)` : ""}</span>
                </span>
                <span className="legal__act">
                  <Button icon={Wrench} disabled={!!busy} onClick={() => repair(x)}>{busy === `${x.kind}:${x.id}` ? "Repairing…" : "Repair"}</Button>
                  <Button variant="ghost" onClick={() => dismiss(x)}>Dismiss</Button>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </Notice>
      {dialog}
    </>
  );
}
