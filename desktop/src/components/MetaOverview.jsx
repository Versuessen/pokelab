import { useState } from "react";
import { ChevronDown, TrendingDown, TrendingUp } from "lucide-react";
import { useApi } from "./lab.jsx";
import { ItemIcon, PokeIcon } from "./poke.jsx";
import { EmptyState, Segmented, Spinner } from "./ui.jsx";

const pctTxt = (x, d = 0) => (x == null ? "–" : `${(x * 100).toFixed(d)}%`);

function Trend({ t }) {
  if (t == null) return <span className="muted small">–</span>;
  const pts = Math.round(t * 1000) / 10;
  if (Math.abs(pts) < 0.5) return <span className="muted small">steady</span>;
  const Up = pts > 0;
  const I = Up ? TrendingUp : TrendingDown;
  return (
    <span className={`small meta__trend ${Up ? "is-up" : "is-down"}`} title="Share in the last 7 days compared with the days before">
      <I size={14} strokeWidth={1.5} aria-hidden="true" /> {Up ? "+" : ""}{pts} pts
    </span>
  );
}

function SetDetail({ s }) {
  if (!s || !s.seen) return <p className="muted small">No moves or items were revealed for this Pokémon in these replays.</p>;
  const row = (label, list, icon) => list?.length > 0 && (
    <div className="meta__setrow">
      <span className="muted small">{label}</span>
      <span className="meta__vals">
        {list.map(([v, p]) => <span key={v} className="meta__val">{icon && <ItemIcon item={v} />}{v} <span className="muted">{pctTxt(p)}</span></span>)}
      </span>
    </div>
  );
  return (
    <div className="meta__set">
      {row("Items", s.items, true)}
      {row("Abilities", s.abilities)}
      {row("Moves", s.moves)}
      {row("Tera", s.tera)}
      <p className="muted small" style={{ margin: 0 }}>Shares of the teams where it was revealed ({s.seen} with moves seen).</p>
    </div>
  );
}

/** What a format looks like right now: usage with trends, common sets, cores. */
export function MetaOverview({ format }) {
  const [days, setDays] = useState(() => { try { return Number(localStorage.getItem("pokelab.metaDays")) || 30; } catch { return 30; } });
  const [open, setOpen] = useState(null);
  const [all, setAll] = useState(false);
  const { data, error } = useApi(`/api/meta?format=${encodeURIComponent(format)}&days=${days}`, [format, days]);
  const pick = (d) => { setDays(d); try { localStorage.setItem("pokelab.metaDays", String(d)); } catch { /* */ } };
  const controls = (
    <div className="meta__head">
      <span className="muted small">
        {data ? `${data.appearances.toLocaleString()} team appearances in public replays and tournaments` : "Loading…"}
      </span>
      <Segmented small label="Time window" value={days} onChange={pick} options={[[7, "7 days"], [30, "30 days"], [90, "90 days"]]} />
    </div>
  );
  if (error) return <>{controls}<p className="muted">The meta overview could not be loaded ({error}).</p></>;
  if (!data) return <>{controls}<Spinner /></>;
  if (!data.appearances) {
    return <>{controls}<EmptyState title="No games in this time window" center>Try a longer window, or open the Teams tab so PokeLab reads recent replays of this format.</EmptyState></>;
  }
  const list = all ? data.species : data.species.slice(0, 15);
  const maxU = Math.max(...data.species.map((s) => s.usage), 0.01);
  return (
    <div className="meta">
      {controls}
      {data.rising.length > 0 && (
        <div className="meta__rising">
          <span className="small"><b>Rising this week</b></span>
          {data.rising.map((s) => (
            <span key={s.name} className="meta__chip"><PokeIcon species={s.name} />{s.name} <Trend t={s.trend} /></span>
          ))}
        </div>
      )}
      <div className="meta__grid">
        <section>
          <h3 className="meta__h">Most used</h3>
          <ol className="meta__list">
            {list.map((s, i) => (
              <li key={s.name}>
                <button type="button" className="meta__row" aria-expanded={open === s.name} onClick={() => setOpen(open === s.name ? null : s.name)}>
                  <span className="muted small num meta__rank">{i + 1}</span>
                  <PokeIcon species={s.name} />
                  <span className="meta__name">{s.name}</span>
                  <span className="meta__bar" aria-hidden="true"><span style={{ width: `${(100 * s.usage) / maxU}%` }} /></span>
                  <span className="num meta__pct">{pctTxt(s.usage, 1)}</span>
                  <span className="small meta__wr num" title={s.winrate == null ? "Too few finished games" : `Won ${pctTxt(s.winrate, 1)} of ${s.decided} finished games`}>
                    {s.winrate == null ? "" : `won ${pctTxt(s.winrate)}`}
                  </span>
                  <Trend t={s.trend} />
                  <ChevronDown size={14} strokeWidth={1.5} aria-hidden="true" className="meta__chev" />
                </button>
                {open === s.name && <SetDetail s={data.sets[s.name]} />}
              </li>
            ))}
          </ol>
          {data.species.length > 15 && (
            <button type="button" className="linkbtn" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${data.species.length}`}</button>
          )}
          <p className="muted small">Share = how many teams include it. Click a Pokémon for its common items, abilities and moves.{!data.trend_ok && " Trends need at least 20 games in the last week and before it."}</p>
        </section>
        <section>
          <h3 className="meta__h">Common partners</h3>
          {data.cores.length ? (
            <ul className="plainlist meta__cores">
              {data.cores.map((c) => (
                <li key={`${c.a}-${c.b}`}>
                  <span className="meta__pair"><PokeIcon species={c.a} /><PokeIcon species={c.b} /></span>
                  <span><b>{c.a} + {c.b}</b><br />
                    <span className="muted small">on {pctTxt(c.usage)} of teams, {c.lift.toFixed(1)}× as often as chance</span></span>
                </li>
              ))}
            </ul>
          ) : <p className="muted small">Not enough games to see pairs yet.</p>}
        </section>
      </div>
    </div>
  );
}
