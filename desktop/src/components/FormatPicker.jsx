import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { formatLabel } from "../lib/dex.js";
import { useApi } from "./lab.jsx";
import { ICON, Spinner } from "./ui.jsx";

/**
 * Every Showdown format, straight from the simulator. Formats PokeLab can
 * train for (singles and doubles) are selectable; new formats
 * (first seen in the last weeks) carry a badge.
 */
export function FormatPicker({ value, onChange }) {
  const { data } = useApi("/api/formats");
  const [q, setQ] = useState("");
  const [all, setAll] = useState(false);
  const groups = useMemo(() => {
    const fs = data?.formats || [];
    const show = fs.filter((f) => (q.trim() ? matches(f.name, q) : all || f.searchShow || f.new || f.current || f.id === value));
    const by = {};
    for (const f of show) {
      const sec = f.section || "Other";
      (by[sec] = by[sec] || []).push(f);
    }
    return Object.entries(by);       // Showdown's own section order (Featured Tiers first)
  }, [data, q, all, value]);
  if (!data) return <Spinner label="Loading formats" />;
  return (
    <div className="fmtpick">
      <div className="ssel__search ssel__search--big">
        <Search {...ICON} aria-hidden="true" />
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search formats, e.g. Reg M-D, OU, BSS" aria-label="Search formats" />
      </div>
      {!groups.length && <p className="muted">No format matches “{q}”.</p>}
      <div className="fmtpick__groups">
        {groups.map(([sec, fs]) => (
          <div key={sec} className="fmtpick__group">
            <div className="fmtpick__sec">{sec}</div>
            <div className="fmtpick__list">
              {fs.map((f) => {
                const ok = f.status === "ready" || f.status === "other";
                const dbl = f.gameType === "doubles";
                return (
                  <button key={f.id} type="button" className="fmtpick__item" aria-pressed={value === f.id} disabled={!ok}
                    onClick={() => onChange(f.id)} title={ok ? undefined : unsupportedWhy(f)}>
                    <span className="fmtpick__name">{formatLabel(f.name)}</span>
                    {f.new && <span className="chip chip--sm chip--new">New</span>}
                    {f.current && !f.new && <span className="chip chip--sm">Current regulation</span>}
                    {!ok && <span className="muted small">{unsupportedWhy(f)}</span>}
                    {ok && dbl && <span className="chip chip--sm">Doubles</span>}
                    {ok && f.pickedTeamSize && f.pickedTeamSize < f.maxTeamSize && <span className="muted small">bring {f.maxTeamSize}, pick {f.pickedTeamSize}</span>}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      {!q && (
        <button type="button" className="linkbtn" onClick={() => setAll((a) => !a)}>
          {all ? "Show only ladder formats" : `Show all ${data.formats.length} formats`}
        </button>
      )}
    </div>
  );
}

/**
 * Words of the query start words of the name: "ou" finds "OU", not "Doubles".
 * Letter codes stay together: "reg m-c" finds "Reg M-C" but not "Reg M-D".
 */
export function matches(name, q) {
  const words = String(name).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  const terms = String(q).toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  if (!terms.length) return true;
  if (terms.every((t) => t.length > 1)) return terms.every((t) => words.some((w) => w.startsWith(t)));
  let at = -1, prevShort = false;
  for (const t of terms) {
    const short = t.length === 1;
    let i = -1;
    for (let j = at + 1; j < words.length; j++) {
      if (!words[j].startsWith(t)) continue;
      if (short && prevShort && j !== at + 1) break;       // "m-c": c right after m
      i = j; break;
    }
    if (i < 0) return false;
    at = i; prevShort = short;
  }
  return true;
}

function unsupportedWhy(f) {
  if (f.status === "random") return "random teams: nothing to train";
  const kind = { triples: "triples", multi: "4 players", freeforall: "free-for-all" }[f.gameType];
  return kind ? `${kind}: not supported` : "not supported";
}

export function formatName(formats, id) {
  const f = (formats || []).find((x) => x.id === id);
  return f ? formatLabel(f.name) : id;
}
