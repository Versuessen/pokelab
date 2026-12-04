import { Lock, LockOpen } from "lucide-react";
import { iconNum, STAT_LABEL, STATS, toID, TYPE_COLOR, useIcons } from "../lib/dex.js";
import { ICON } from "./ui.jsx";

/** Showdown menu sprite (40×30) for a species, scaled with crisp pixels. */
export function PokeIcon({ species, scale = 1, title }) {
  const { species: map, sheet } = useIcons();
  const w = 40 * scale, h = 30 * scale;
  if (!species) return <span className="pokeicon pokeicon--empty" style={{ width: w, height: h }} aria-hidden="true" />;
  if (!sheet) {
    return (
      <span className="pokeicon pokeicon--text" style={{ width: w, height: h }} title={title ?? species} aria-hidden="true">
        {String(species).slice(0, 2)}
      </span>
    );
  }
  const n = iconNum(map, species);
  return (
    <span className="pokeicon" role="img" aria-label={species} title={title ?? species}
      style={{
        width: w, height: h, backgroundImage: `url(${sheet})`,
        backgroundSize: `${480 * scale}px auto`,
        backgroundPosition: `-${(n % 12) * 40 * scale}px -${Math.floor(n / 12) * 30 * scale}px`,
      }} />
  );
}

/** Showdown item sprite (24×24). */
export function ItemIcon({ item, scale = 1 }) {
  const { items, itemSheet } = useIcons();
  if (!item || !itemSheet) return null;
  const n = items[toID(item)] ?? 0;
  const s = 24 * scale;
  return (
    <span className="itemicon" role="img" aria-label={item} title={item}
      style={{
        width: s, height: s, backgroundImage: `url(${itemSheet})`, backgroundSize: `${384 * scale}px auto`,
        backgroundPosition: `-${(n % 16) * s}px -${Math.floor(n / 16) * s}px`,
      }} />
  );
}

export function TypeBadge({ type, small }) {
  if (!type) return null;
  return <span className={`typebadge${small ? " typebadge--sm" : ""}`} style={{ background: TYPE_COLOR[type] || "#777" }}>{type}</span>;
}

/** Six icons in a row (library cards, training list). */
export function TeamStrip({ species = [], size = 6, scale = 1 }) {
  const list = [...species];
  while (list.length < size) list.push(null);
  return (
    <span className="teamstrip">
      {list.slice(0, Math.max(size, species.length)).map((sp, i) => <PokeIcon key={i} species={sp} scale={scale} />)}
    </span>
  );
}

export function LockToggle({ value, onChange, species }) {
  const next = value === null || value === undefined ? "species" : value === "species" ? "set" : null;
  const label = !value ? "Not locked: training may replace this Pokémon"
    : value === "species" ? "Locked Pokémon: training keeps it and may tune its set"
      : "Locked set: training keeps this Pokémon exactly as it is";
  const I = value ? Lock : LockOpen;
  return (
    <button type="button" className={`lock${value ? ` lock--${value}` : ""}`} onClick={(e) => { e.stopPropagation(); onChange(next); }}
      aria-label={`${label}${species ? ` (${species})` : ""}. Click to change.`} title={`${label}. Click to change.`}>
      <I {...ICON} size={15} aria-hidden="true" />
      {value === "set" && <span className="lock__all">set</span>}
    </button>
  );
}

/** One set, read-only: icon, name, item, ability, moves, nature/spread. */
export function MonCard({ set, changed = {}, stats, locked, compact }) {
  if (!set) return null;
  const evs = set.evs || {};
  const spread = STATS.filter((k) => evs[k]).map((k) => `${evs[k]} ${STAT_LABEL[k]}`).join(" / ");
  const ch = (k) => (changed[k] ? " is-changed" : "");
  return (
    <div className={`moncard${compact ? " moncard--compact" : ""}`}>
      <div className="moncard__head">
        <PokeIcon species={set.species} scale={compact ? 1 : 2} />
        <div className="moncard__name">
          <div className={`moncard__species${ch("species")}`}>{set.species}{locked && <Lock {...ICON} size={13} className="moncard__lock" aria-label="locked" />}</div>
          <div className={`moncard__item${ch("item")}`}><ItemIcon item={set.item} /> {set.item || "No item"}</div>
        </div>
      </div>
      {!compact && <div className={`moncard__line${ch("ability")}`}><span className="muted">Ability</span> {set.ability || "–"}</div>}
      <ul className="moncard__moves">
        {(set.moves || []).map((m, i) => <li key={i} className={changed.moves?.includes?.(m) ? "is-changed" : ""}>{m}</li>)}
      </ul>
      {!compact && (
        <div className={`moncard__line small${ch("spread")}`}>
          <span className="muted">{set.nature || "Serious"}</span> {spread || "no investment"}
          {set.teraType ? <> · <span className="muted">Tera</span> {set.teraType}</> : null}
        </div>
      )}
      {stats && <StatBars stats={stats.stats} level={stats.level} />}
    </div>
  );
}

export function StatBars({ stats, level }) {
  if (!stats) return null;
  const max = Math.max(...STATS.map((k) => stats[k] || 0), 1);
  return (
    <div className="statbars" aria-label={`Stats at level ${level}`}>
      {STATS.map((k) => (
        <div className="statbars__row" key={k}>
          <span className="statbars__k">{STAT_LABEL[k]}</span>
          <span className="statbars__bar"><span style={{ width: `${(100 * (stats[k] || 0)) / max}%` }} /></span>
          <span className="statbars__v num">{stats[k] ?? "–"}</span>
        </div>
      ))}
    </div>
  );
}

/** What differs between two sets (for highlighting what training changed). */
export function setDiff(a, b) {
  if (!a || !b) return { species: !!(a || b) };
  if (toID(a.species) !== toID(b.species)) return { species: true, item: true, ability: true, spread: true, moves: b.moves || [] };
  const sameSpread = (a.nature || "") === (b.nature || "") && STATS.every((k) => ((a.evs || {})[k] || 0) === ((b.evs || {})[k] || 0));
  const am = new Set((a.moves || []).map(toID));
  return {
    item: toID(a.item) !== toID(b.item),
    ability: toID(a.ability) !== toID(b.ability),
    spread: !sameSpread || toID(a.teraType) !== toID(b.teraType),
    moves: (b.moves || []).filter((m) => !am.has(toID(m))),
  };
}
