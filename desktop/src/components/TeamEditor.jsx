import { useEffect, useMemo, useState } from "react";
import { ClipboardCopy, ClipboardPaste, Plus, Search, Trash2, X } from "lucide-react";
import { api } from "../lib/api.js";
import { useDiscord } from "../lib/discord.js";
import { STAT_LABEL, STATS, toID, usePool, useMovepool } from "../lib/dex.js";
import { useApp } from "../state/store.jsx";
import { ItemIcon, LockToggle, PokeIcon, TypeBadge } from "./poke.jsx";
import { SearchSelect } from "./pick.jsx";
import { Button, Dialog, ICON, Input, Notice, Select } from "./ui.jsx";

const NOISE = /bring at least|has no moves|Stat Points|\bEVs?\b|forget|Nature|must have|at least \d+ Pok|needs to have an ability|No Ability/i;

/**
 * The team being prepared for training: up to six slots, each empty, a bare
 * species or a full set. Empty fields mean "Auto": training fills and tunes them.
 */
export function TeamEditor({ format, team, setTeam, locks, setLocks }) {
  const { pool } = usePool(format);
  const { toast } = useApp();
  const [edit, setEdit] = useState(null);           // slot index being edited
  const [paste, setPaste] = useState(false);
  const [problems, setProblems] = useState([]);
  const size = Math.min(6, pool?.format?.maxTeamSize || 6);
  useDiscord(edit != null ? { kind: "edit", species: team[edit]?.species || null } : null);

  useEffect(() => {
    const sets = team.filter(Boolean);
    if (!format || !sets.length) { setProblems([]); return; }
    const t = setTimeout(() => {
      api("POST", "/api/validate", { format, sets: sets.map((s) => fillForCheck(s, pool)) })
        .then((r) => setProblems((r.problems || []).filter((p) => !NOISE.test(p))))
        .catch(() => setProblems([]));
    }, 500);
    return () => clearTimeout(t);
  }, [format, team, pool]);

  const setSlot = (i, s) => setTeam((t) => { const n = [...t]; n[i] = s; return n; });
  const setLock = (i, v) => setLocks((l) => { const n = { ...l }; if (v) n[i] = v; else delete n[i]; return n; });
  const copy = async () => {
    try {
      const r = await api("POST", "/api/export", { sets: team.filter(Boolean).map((s) => fillForCheck(s, pool)) });
      await navigator.clipboard.writeText(r.text);
      toast("Team copied in Showdown's format", "positive");
    } catch (e) { toast(e.message, "negative"); }
  };

  const slots = [...team];
  while (slots.length < size) slots.push(null);

  return (
    <div className="teamedit">
      <div className="teamedit__grid">
        {slots.slice(0, size).map((s, i) => (
          <SlotCard key={i} set={s} lock={locks[i]} pool={pool}
            onOpen={() => setEdit(i)} onLock={(v) => setLock(i, v)}
            onClear={() => { setSlot(i, null); setLock(i, null); }} />
        ))}
      </div>
      <div className="actions" style={{ marginTop: 10 }}>
        <Button icon={ClipboardPaste} onClick={() => setPaste(true)}>Paste a Showdown team</Button>
        {team.some(Boolean) && <Button variant="ghost" icon={ClipboardCopy} onClick={copy}>Copy for Showdown</Button>}
        {team.some(Boolean) && <Button variant="ghost" icon={Trash2} onClick={() => { setTeam(Array(size).fill(null)); setLocks({}); }}>Clear</Button>}
      </div>
      {problems.length > 0 && <div style={{ marginTop: 10 }}><Notice tone="warn">Not allowed in this format: {problems.slice(0, 3).join(" ")}</Notice></div>}
      {edit !== null && pool && (
        <SlotEditor format={format} pool={pool} set={slots[edit]} others={slots.filter((x, j) => x && j !== edit)}
          onClose={() => setEdit(null)} onSave={(s) => { setSlot(edit, s); setEdit(null); }} />
      )}
      <PasteDialog open={paste} onClose={() => setPaste(false)} size={size}
        onImport={(sets) => { const n = Array(size).fill(null); sets.slice(0, size).forEach((s, i) => { n[i] = s; }); setTeam(n); setLocks({}); setPaste(false); }} />
    </div>
  );
}

/** Showdown's validator needs some value in every field; Auto fields get placeholders that don't trigger rules. */
function fillForCheck(s, pool) {
  const out = { ...s, moves: (s.moves || []).filter(Boolean) };
  if (!out.ability && pool?.bySpecies?.[s.species]) out.ability = Object.values(pool.bySpecies[s.species].abilities)[0];
  return out;
}

function SlotCard({ set, lock, pool, onOpen, onLock, onClear }) {
  if (!set) {
    return (
      <button type="button" className="slot slot--empty" onClick={onOpen}>
        <Plus {...ICON} aria-hidden="true" />
        <span>Add a Pokémon</span>
        <span className="muted small">or leave empty: PokeLab picks one</span>
      </button>
    );
  }
  const info = pool?.bySpecies?.[set.species];
  const moves = set.moves || [];
  return (
    <div className={`slot${lock ? " slot--locked" : ""}`} role="button" tabIndex={0} onClick={onOpen}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onOpen())}
      aria-label={`${set.species}: edit`}>
      <div className="slot__top">
        <PokeIcon species={set.species} scale={2} />
        <div className="slot__name">
          <div className="slot__species">{set.species}</div>
          <div className="slot__types">{(info?.types || []).map((t) => <TypeBadge key={t} type={t} small />)}</div>
        </div>
        <LockToggle value={lock} onChange={onLock} species={set.species} />
      </div>
      <div className="slot__line"><ItemIcon item={set.item} /> {set.item || <span className="muted">Item: auto</span>}</div>
      <div className="slot__moves">
        {[0, 1, 2, 3].map((i) => <span key={i} className={moves[i] ? "" : "muted"}>{moves[i] || "auto"}</span>)}
      </div>
      <button type="button" className="slot__clear btn btn--ghost btn--icon" aria-label={`Remove ${set.species}`}
        onClick={(e) => { e.stopPropagation(); onClear(); }}><X {...ICON} size={14} /></button>
    </div>
  );
}

function SpeciesPicker({ pool, format, taken, onPick }) {
  const [q, setQ] = useState("");
  const [popular, setPopular] = useState([]);
  useEffect(() => {
    api("GET", `/api/library/facets?format=${encodeURIComponent(format)}&kind=species`)
      .then((r) => setPopular((r.values || []).map((v) => v.value))).catch(() => {});
  }, [format]);
  const takenBase = new Set(taken.map((s) => pool.bySpecies[s.species]?.baseSpecies || s.species));
  const rank = useMemo(() => Object.fromEntries(popular.map((n, i) => [n, i])), [popular]);
  const list = useMemo(() => {
    const t = toID(q);
    let all = pool.species.filter((s) => !takenBase.has(s.baseSpecies));
    if (t) {
      all = all.filter((s) => toID(s.name).includes(t) || s.types.some((x) => toID(x) === t) ||
        Object.values(s.abilities).some((a) => toID(a).includes(t)));
    }
    return all.sort((a, b) => (rank[a.name] ?? 1e6) - (rank[b.name] ?? 1e6) || a.name.localeCompare(b.name)).slice(0, 150);
  }, [q, pool, rank, taken]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="speciespick">
      <div className="ssel__search ssel__search--big">
        <Search {...ICON} aria-hidden="true" />
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, type or ability"
          aria-label="Search Pokémon" onKeyDown={(e) => e.key === "Enter" && list[0] && onPick(list[0].name)} />
      </div>
      <div className="muted small" style={{ margin: "6px 2px" }}>
        {pool.species.length} Pokémon are allowed in this format{popular.length ? "; the most played come first" : ""}.
      </div>
      <ul className="speciespick__list">
        {list.map((s) => (
          <li key={s.id}>
            <button type="button" className="speciespick__row" onClick={() => onPick(s.name)}>
              <PokeIcon species={s.name} />
              <span className="speciespick__name">{s.name}</span>
              <span className="speciespick__types">{s.types.map((t) => <TypeBadge key={t} type={t} small />)}</span>
              <span className="speciespick__bst num muted">{Object.values(s.baseStats).reduce((a, b) => a + b, 0)}</span>
              {rank[s.name] !== undefined && rank[s.name] < 30 && <span className="chip chip--sm">popular</span>}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function SlotEditor({ format, pool, set, others, onClose, onSave }) {
  const [s, setS] = useState(() => set ? JSON.parse(JSON.stringify(set)) : null);
  const meta = pool.format;
  const info = s ? pool.bySpecies[s.species] : null;
  const movepool = useMovepool(format, s?.species);
  const up = (k, v) => setS((x) => ({ ...x, [k]: v }));
  const per = meta.perStatMax || 252;
  const budget = meta.evLimit || 510;
  const evs = s?.evs || {};
  const used = STATS.reduce((a, k) => a + (Number(evs[k]) || 0), 0);
  const takenItems = new Set(others.map((o) => toID(o.item)).filter(Boolean));
  const itemClause = !!meta.itemClause;

  if (!s) {
    return (
      <Dialog open onClose={onClose} title="Choose a Pokémon" wide>
        <SpeciesPicker pool={pool} format={format} taken={others} onPick={(name) => setS({ species: name, moves: [] })} />
      </Dialog>
    );
  }
  const moveOpts = (movepool || []).map((m) => ({ value: m.name, label: m.name, hint: `${m.type} · ${m.category}${m.basePower ? ` · ${m.basePower}` : ""}` }));
  const itemOpts = pool.items.map((i) => ({
    value: i.name, label: i.name, icon: <ItemIcon item={i.name} />,
    hint: itemClause && takenItems.has(toID(i.name)) ? "already used" : (i.megaStone ? "Mega Stone" : ""),
  }));
  const abilities = Object.values(info?.abilities || {});
  return (
    <Dialog open onClose={onClose} wide title={null} labelledBy="slot-title"
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" onClick={() => onSave(clean(s))}>Done</Button></>}>
      <div className="sloted__head">
        <PokeIcon species={s.species} scale={2} />
        <div>
          <h2 className="dialog__title" id="slot-title" style={{ margin: 0 }}>{s.species}</h2>
          <div className="slot__types">{(info?.types || []).map((t) => <TypeBadge key={t} type={t} small />)}</div>
        </div>
        <Button variant="ghost" onClick={() => setS(null)}>Change Pokémon</Button>
      </div>
      <p className="muted small">Leave anything on <b>Auto</b>: training chooses it, and it tunes the rest too unless you lock the whole set.</p>
      <div className="sloted__grid">
        <label className="sloted__field"><span>Item</span>
          <SearchSelect auto label="Item" value={s.item || ""} options={itemOpts} onChange={(v) => up("item", v)} />
        </label>
        <label className="sloted__field"><span>Ability</span>
          <Select value={s.ability || ""} onChange={(e) => up("ability", e.target.value)}
            options={[["", "Auto"], ...abilities.map((a) => [a, a])]} />
        </label>
        {[0, 1, 2, 3].map((i) => (
          <label className="sloted__field" key={i}><span>Move {i + 1}</span>
            <SearchSelect auto label={`Move ${i + 1}`} value={(s.moves || [])[i] || ""}
              options={moveOpts.filter((o) => o.value === (s.moves || [])[i] || !(s.moves || []).includes(o.value))}
              onChange={(v) => { const m = [...(s.moves || [])]; m[i] = v; up("moves", m); }} />
          </label>
        ))}
        <label className="sloted__field"><span>Nature</span>
          <Select value={s.nature || ""} onChange={(e) => up("nature", e.target.value)}
            options={[["", "Auto"], ...pool.natures.map((n) => [n.name, n.plus ? `${n.name} (+${STAT_LABEL[n.plus]} −${STAT_LABEL[n.minus]})` : n.name])]} />
        </label>
        {meta.tera && (
          <label className="sloted__field"><span>Tera type</span>
            <Select value={s.teraType || ""} onChange={(e) => up("teraType", e.target.value)} options={[["", "Auto"], ...pool.types.map((t) => [t, t])]} />
          </label>
        )}
      </div>
      <div className="sloted__spread">
        <div className="sloted__spreadhead">
          <span>{meta.statSystem === "statpoints" ? "Stat Points" : "EVs"}</span>
          <span className={`num small ${used > budget ? "neg" : "muted"}`}>{used} / {budget}{!used ? " · Auto" : ""}</span>
        </div>
        <div className="sloted__stats">
          {STATS.map((k) => (
            <label key={k} className="sloted__stat">
              <span>{STAT_LABEL[k]}</span>
              <input type="range" min={0} max={per} step={meta.statSystem === "statpoints" ? 1 : 4} value={Number(evs[k]) || 0}
                onChange={(e) => up("evs", { ...evs, [k]: Number(e.target.value) })} aria-label={`${STAT_LABEL[k]} investment`} />
              <Input small value={evs[k] || 0} onChange={(e) => up("evs", { ...evs, [k]: Math.max(0, Math.min(per, Number(e.target.value) || 0)) })}
                aria-label={`${STAT_LABEL[k]} value`} style={{ width: 56 }} />
              <span className="muted num small">base {info?.baseStats?.[k]}</span>
            </label>
          ))}
        </div>
      </div>
    </Dialog>
  );
}

function clean(s) {
  const out = { species: s.species };
  if (s.item) out.item = s.item;
  if (s.ability) out.ability = s.ability;
  const moves = (s.moves || []).filter(Boolean);
  if (moves.length) out.moves = moves;
  if (s.nature) out.nature = s.nature;
  if (s.teraType) out.teraType = s.teraType;
  const evs = s.evs || {};
  if (STATS.some((k) => Number(evs[k]))) out.evs = Object.fromEntries(STATS.map((k) => [k, Number(evs[k]) || 0]));
  if (s.ivs) out.ivs = s.ivs;
  if (s.level) out.level = s.level;
  return out;
}

function PasteDialog({ open, onClose, onImport, size }) {
  const [text, setText] = useState("");
  const [err, setErr] = useState(null);
  const go = async () => {
    try {
      const r = await api("POST", "/api/import", { text });
      if (!r.sets?.length) throw new Error("No Pokémon found in that text.");
      onImport(r.sets.slice(0, size).map(clean));
      setText("");
      setErr(null);
    } catch (e) { setErr(e.message); }
  };
  return (
    <Dialog open={open} onClose={onClose} title="Paste a Showdown team"
      text="Copy a team from Showdown's teambuilder (Import/Export) or a Pokepaste and paste it here."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" onClick={go} disabled={!text.trim()}>Use this team</Button></>}>
      <textarea className="input editor" style={{ minHeight: 260 }} value={text} onChange={(e) => setText(e.target.value)}
        placeholder={"Garchomp @ Life Orb\nAbility: Rough Skin\n- Earthquake\n…"} aria-label="Team text" />
      {err && <Notice tone="neg">{err}</Notice>}
    </Dialog>
  );
}
