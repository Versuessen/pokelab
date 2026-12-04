import { useMemo, useRef, useState } from "react";
import { ChevronDown, Search } from "lucide-react";
import { ICON, useDismiss } from "./ui.jsx";

/**
 * A button that opens a searchable list. options: [{value, label, hint, icon}].
 * `auto` adds a first "Auto" entry (value ""), meaning: PokeLab decides.
 */
export function SearchSelect({ value, onChange, options, placeholder = "Choose…", auto, label, limit = 120, wide }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const ref = useRef(null);
  const btn = useRef(null);
  useDismiss(open, setOpen, ref, btn);
  const list = useMemo(() => {
    const t = q.trim().toLowerCase();
    const all = auto ? [{ value: "", label: "Auto", hint: "PokeLab decides" }, ...options] : options;
    return (t ? all.filter((o) => o.label.toLowerCase().includes(t) || (o.hint || "").toLowerCase().includes(t)) : all).slice(0, limit);
  }, [q, options, auto, limit]);
  const cur = options.find((o) => o.value === value);
  return (
    <div className={`ssel${wide ? " ssel--wide" : ""}`} ref={ref}>
      <button type="button" ref={btn} className={`ssel__btn${!value ? " is-auto" : ""}`} aria-haspopup="listbox" aria-expanded={open}
        aria-label={label} onClick={() => { setOpen((o) => !o); setQ(""); }}>
        {cur?.icon}
        <span className="ssel__val">{cur ? cur.label : value || (auto ? "Auto" : placeholder)}</span>
        <ChevronDown {...ICON} size={14} aria-hidden="true" />
      </button>
      {open && (
        <div className="ssel__pop" role="dialog" aria-label={label}>
          <div className="ssel__search">
            <Search {...ICON} size={14} aria-hidden="true" />
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search"
              onKeyDown={(e) => { if (e.key === "Enter" && list[0]) { onChange(list[0].value); setOpen(false); } }} />
          </div>
          <ul className="ssel__list" role="listbox">
            {list.map((o) => (
              <li key={o.value || "__auto"}>
                <button type="button" role="option" aria-selected={o.value === value} className="ssel__opt"
                  onClick={() => { onChange(o.value); setOpen(false); btn.current?.focus(); }}>
                  {o.icon}
                  <span className="ssel__label">{o.label}</span>
                  {o.hint && <span className="ssel__hint">{o.hint}</span>}
                </button>
              </li>
            ))}
            {!list.length && <li className="muted small" style={{ padding: 8 }}>Nothing matches.</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
