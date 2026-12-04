import { useEffect, useRef, useState } from "react";
import { Info, Minus, Plus, RotateCcw } from "lucide-react";
import { useApi } from "./lab.jsx";
import { Button, ICON } from "./ui.jsx";

const GROUPS = [
  ["reward", "Rewards", "What counts as a good result"],
  ["training", "Training", "How the training searches"],
];

export function defaultLevels(defs) {
  return Object.fromEntries((defs || []).map((d) => [d.key, d.default]));
}

export function useSettingDefs() {
  const { data } = useApi("/api/training-settings");
  return data?.settings || null;
}

export function changedCount(defs, levels) {
  if (!defs || !levels) return 0;
  return defs.filter((d) => levels[d.key] !== undefined && levels[d.key] !== d.default).length;
}

/**
 * Reward weights and training settings as bars with -/+ (levels 0..10).
 * Every row has an (i) that explains what is rewarded and what more or less does.
 */
export function TrainingSettings({ levels, onChange }) {
  const defs = useSettingDefs();
  const [info, setInfo] = useState(null);
  const [armed, setArmed] = useState(false);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  if (!defs) return null;
  const cur = { ...defaultLevels(defs), ...(levels || {}) };
  const set = (k, v) => onChange({ ...cur, [k]: v });
  const reset = () => {
    if (!armed) {
      setArmed(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setArmed(false), 4000);
      return;
    }
    setArmed(false);
    onChange(defaultLevels(defs));
  };
  const changed = changedCount(defs, cur);
  return (
    <div className="tsettings">
      {GROUPS.map(([g, title, sub]) => (
        <section key={g} className="tsettings__group">
          <div className="tsettings__gh"><b>{title}</b> <span className="muted small">{sub}</span></div>
          {defs.filter((d) => d.group === g).map((d) => {
            const v = cur[d.key];
            const min = d.min ?? 0;
            const open = info === d.key;
            return (
              <div key={d.key} className={`tsrow${v !== d.default ? " is-changed" : ""}`}>
                <div className="tsrow__head">
                  <span className="tsrow__title">{d.title}</span>
                  <button type="button" className="tsrow__info" aria-expanded={open} aria-label={`What "${d.title}" does`}
                    onClick={() => setInfo(open ? null : d.key)}>
                    <Info {...ICON} size={14} aria-hidden="true" />
                  </button>
                  <span className="tsrow__val num small">{v === d.default ? "default" : `${v} / 10`}</span>
                </div>
                <div className="tsrow__ctl">
                  <button type="button" className="tsrow__btn" aria-label={`Less ${d.title}`} disabled={v <= min} onClick={() => set(d.key, v - 1)}>
                    <Minus {...ICON} size={14} aria-hidden="true" />
                  </button>
                  <div className="tsbar" role="meter" aria-valuemin={min} aria-valuemax={10} aria-valuenow={v} aria-label={d.title}>
                    {Array.from({ length: 10 }, (_, i) => (
                      <span key={i} className={`tsbar__seg${i < v ? " is-on" : ""}${i < min ? " is-min" : ""}`} />
                    ))}
                    <span className="tsbar__default" style={{ left: `${d.default * 10}%` }} title={`Default: ${d.default}`} />
                  </div>
                  <button type="button" className="tsrow__btn" aria-label={`More ${d.title}`} disabled={v >= 10} onClick={() => set(d.key, v + 1)}>
                    <Plus {...ICON} size={14} aria-hidden="true" />
                  </button>
                </div>
                {open && (
                  <div className="tsrow__more small">
                    <p>{d.info}</p>
                    <p><b>More:</b> {d.up}</p>
                    <p><b>Less:</b> {d.down}</p>
                  </div>
                )}
              </div>
            );
          })}
        </section>
      ))}
      <div className="tsettings__foot">
        <span className="muted small">{changed ? `${changed} setting${changed === 1 ? "" : "s"} changed from the defaults` : "All settings are at their defaults"}</span>
        <Button variant={armed ? "danger" : "ghost"} icon={RotateCcw} onClick={reset} disabled={!changed && !armed}>
          {armed ? "Press again to reset" : "Reset to defaults"}
        </Button>
      </div>
    </div>
  );
}
