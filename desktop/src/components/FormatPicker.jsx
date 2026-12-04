import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { formatLabel } from "../lib/dex.js";
import { useApi } from "./lab.jsx";
import { ICON, Spinner } from "./ui.jsx";

const SECTION_ORDER = ["Champions", "S/V Singles", "S/V Doubles", "National Dex", "Other Metagames", "Past Gens OU", "Past Generations", "Doubles"];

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
    const t = q.trim().toLowerCase();
    const show = fs.filter((f) => (t ? f.name.toLowerCase().includes(t) : all || f.searchShow || f.new || f.current || f.id === value));
    const by = {};
    for (const f of show) {
      const sec = f.section || "Other";
      (by[sec] = by[sec] || []).push(f);
    }
    return Object.entries(by).sort(([a], [b]) => {
      const ia = SECTION_ORDER.indexOf(a), ib = SECTION_ORDER.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
    });
  }, [data, q, all, value]);
  if (!data) return <Spinner label="Loading formats" />;
  return (
    <div className="fmtpick">
      <div className="ssel__search ssel__search--big">
        <Search {...ICON} aria-hidden="true" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search formats, e.g. Reg M-D, OU, BSS" aria-label="Search formats" />
      </div>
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
                    onClick={() => onChange(f.id)} title={ok ? f.name : "Only singles and doubles formats can be trained"}>
                    <span className="fmtpick__name">{formatLabel(f.name)}</span>
                    {f.new && <span className="chip chip--sm chip--new">New</span>}
                    {f.current && !f.new && <span className="chip chip--sm">Current regulation</span>}
                    {!ok && <span className="muted small">{f.gameType === "triples" ? "triples" : f.gameType === "multi" ? "4 players" : f.gameType === "freeforall" ? "free-for-all" : ""}: not supported</span>}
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

export function formatName(formats, id) {
  const f = (formats || []).find((x) => x.id === id);
  return f ? formatLabel(f.name) : id;
}
