import { useEffect, useMemo, useState } from "react";
import { Check, ExternalLink, RefreshCw, X } from "lucide-react";
import { api, openUrl } from "../lib/api.js";
import { useApp } from "../state/store.jsx";
import { ItemIcon, PokeIcon, TeamStrip } from "./poke.jsx";
import { SearchSelect } from "./pick.jsx";
import { Button, Dialog, EmptyState, ICON, Segmented, Spinner, Tabs } from "./ui.jsx";

const SORTS = [["played", "Most played"], ["popular", "Trending"], ["rating", "Highest rated"], ["recent", "Newest"], ["tournament", "Tournament teams"], ["match", "Best-of-3 matches"], ["paste", "Shared teams"], ["sample", "Sample teams"]];
const SOURCE_TABS = { sample: "sample", tournament: "tournament", paste: "paste", match: "match" };

/** One line about where a team comes from and how it did. */
function teamStats(t, sort, days) {
  const src = String(t.source || "");
  const parts = [];
  if (src.includes("replay") && t.n) {
    parts.push(`${t.n}× played${sort === "popular" ? ` · ${t.n_window} in ${days} days` : ""}`);
    if (t.max_rating) parts.push(`best rating ${t.max_rating}`);
    if (t.decided >= 3) parts.push(`won ${Math.round((100 * t.wins) / t.decided)}%`);
  }
  if (src.includes("tournament")) parts.push("tournament team");
  if (src.includes("paste")) parts.push("shared on VGCPastes");
  if (src.includes("match")) parts.push("played in best-of-3 matches");
  if (src.includes("sample")) parts.push("sample team");
  if (t.complete) parts.push("full sets");
  return parts.join(" · ");
}

function ago(ts) {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

/**
 * Teams people play in one format, from public replays and sample teams.
 * onUse(detail) adds a "use" button to each team; with pickMode the user
 * ticks teams instead (opponent selection).
 */
export function LibraryBrowser({ format, onUse, useLabel = "Use this team", pickMode, picked = [], setPicked }) {
  const { ready } = useApp();
  const [sort, setSort] = useState("played");
  const [days, setDays] = useState(30);
  const [filters, setFilters] = useState({ species: [], moves: [], items: [] });
  const [data, setData] = useState(null);
  const [facets, setFacets] = useState({ species: [], move: [], item: [] });
  const [open, setOpen] = useState(null);
  const [limit, setLimit] = useState(40);
  const [reload, setReload] = useState(0);

  const query = useMemo(() => {
    const p = new URLSearchParams({ format, sort: SOURCE_TABS[sort] ? "played" : sort, days: String(days), limit: String(limit) });
    if (SOURCE_TABS[sort]) p.set("source", SOURCE_TABS[sort]);
    for (const [k, v] of Object.entries(filters)) if (v.length) p.set(k, v.join(","));
    return `/api/library?${p}`;
  }, [format, sort, days, filters, limit]);

  useEffect(() => {
    if (!ready || !format) return;
    let stop = false, timer;
    const load = async () => {
      try {
        const d = await api("GET", query);
        if (stop) return;
        setData(d);
        if (d.crawl?.status === "running" || (!d.total && !d.crawl?.last_run)) timer = setTimeout(load, 4000);
      } catch { if (!stop) timer = setTimeout(load, 5000); }
    };
    load();
    return () => { stop = true; clearTimeout(timer); };
  }, [ready, query, format, reload]);

  useEffect(() => {
    if (!ready || !format) return;
    Promise.all(["species", "move", "item"].map((k) =>
      api("GET", `/api/library/facets?format=${encodeURIComponent(format)}&kind=${k}`).then((r) => [k, r.values]).catch(() => [k, []])))
      .then((xs) => setFacets(Object.fromEntries(xs)));
  }, [ready, format, data?.crawl?.replays]);

  const add = (k, v) => v && setFilters((f) => ({ ...f, [k]: f[k].includes(v) ? f[k] : [...f[k], v] }));
  const drop = (k, v) => setFilters((f) => ({ ...f, [k]: f[k].filter((x) => x !== v) }));
  const crawl = data?.crawl || {};
  const running = crawl.status === "running";
  const refresh = () => api("POST", `/api/library/refresh?format=${encodeURIComponent(format)}`)
    .then(() => setTimeout(() => setReload((n) => n + 1), 600)).catch(() => {});

  return (
    <div className="library">
      <div className="library__bar">
        <Tabs value={sort} onChange={setSort} options={SORTS} label="Sort teams" />
        {sort === "popular" && <Segmented small value={days} onChange={setDays} options={[[7, "7 days"], [30, "30 days"], [90, "90 days"]]} label="Time span" />}
      </div>
      <div className="library__filters">
        <SearchSelect label="Filter by Pokémon" placeholder="+ Pokémon" value="" onChange={(v) => add("species", v)}
          options={facets.species.map((f) => ({ value: f.value, label: f.value, hint: `${f.n} teams`, icon: <PokeIcon species={f.value} /> }))} />
        <SearchSelect label="Filter by move" placeholder="+ Move" value="" onChange={(v) => add("moves", v)}
          options={facets.move.map((f) => ({ value: f.value, label: f.value, hint: `${f.n} teams` }))} />
        <SearchSelect label="Filter by item" placeholder="+ Item" value="" onChange={(v) => add("items", v)}
          options={facets.item.map((f) => ({ value: f.value, label: f.value, hint: `${f.n} teams`, icon: <ItemIcon item={f.value} /> }))} />
        {Object.entries(filters).flatMap(([k, vs]) => vs.map((v) => (
          <button key={k + v} type="button" className="chip chip--filter" onClick={() => drop(k, v)} aria-label={`Remove filter ${v}`}>
            {k === "species" && <PokeIcon species={v} />}{k === "items" && <ItemIcon item={v} />}{v}<X {...ICON} size={12} />
          </button>
        )))}
      </div>
      <div className="library__status muted small">
        {running && <Spinner label="Reading replays" />}
        <span>
          {data ? `${data.total} teams${SOURCE_TABS[sort] ? "" : ` from ${crawl.replays || 0} public replays and other sources`}` : "Loading…"}
          {crawl.last_run ? ` · updated ${ago(crawl.last_run)}` : running ? " · reading recent replays, the first time takes a minute" : ""}
        </span>
        {!running && data && <button type="button" className="linkbtn" onClick={refresh}><RefreshCw {...ICON} size={12} /> Refresh</button>}
      </div>
      {data && !(data.teams || []).length && !running && (
        <EmptyState title="No teams yet" center>
          {filters.species.length + filters.moves.length + filters.items.length ? "No team matches these filters."
            : sort === "tournament" ? "No tournament teams for this format (tournament lists are read for VGC formats)."
              : sort === "sample" ? "Smogon has no sample teams for this format."
                : sort === "match" ? "No best-of-3 matches (unrated games like tournament rounds) were found in this format's public replays yet."
                : sort === "paste" ? "The VGCPastes repository has no teams for this format (it covers VGC regulations)."
                : "No public replays of this format were found yet."}
        </EmptyState>
      )}
      <ul className="library__list">
        {(data?.teams || []).map((t) => {
          const isPicked = picked.includes(t.team_key);
          return (
            <li key={t.team_key} className={`libteam${isPicked ? " is-picked" : ""}`}>
              <button type="button" className="libteam__main" onClick={() => setOpen(t.team_key)}>
                <TeamStrip species={t.species || []} />
                <span className="libteam__name">{t.name || (t.species || []).join(" · ")}</span>
                <span className="libteam__stats small muted">{teamStats(t, sort, days)}</span>
              </button>
              {pickMode && (
                <Button variant={isPicked ? "primary" : "secondary"} icon={isPicked ? Check : undefined}
                  onClick={() => setPicked(isPicked ? picked.filter((k) => k !== t.team_key) : [...picked, t.team_key])}>
                  {isPicked ? "Chosen" : "Choose"}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {data && (data.teams || []).length < data.total && (
        <div style={{ textAlign: "center", marginTop: 8 }}><Button variant="ghost" onClick={() => setLimit((l) => l + 40)}>Show more</Button></div>
      )}
      <p className="muted small" style={{ marginTop: 12 }}>
        Showdown has no public list of every team played. These are the teams in replays players saved publicly, Smogon sample teams and, for VGC, teams from tournaments with their results (Limitless) and teams players shared in the VGCPastes repository.
        Replays show the whole team at team preview and every move, item and ability used in the battle; open-team-sheet formats show complete sets.
      </p>
      {open && <TeamDetail id={open} onClose={() => setOpen(null)} onUse={onUse && ((d) => { setOpen(null); onUse(d); })} useLabel={useLabel} />}
    </div>
  );
}

function TeamDetail({ id, onClose, onUse, useLabel }) {
  const [d, setD] = useState(null);
  useEffect(() => { api("GET", `/api/library/team/${id}`).then(setD).catch(() => setD({ error: true })); }, [id]);
  const sets = d?.sets ? Object.fromEntries(d.sets.map((s) => [s.species || s.name, s])) : null;
  return (
    <Dialog open onClose={onClose} wide title={d?.name || "Team"}
      footer={<>{d?.replays?.length > 0 && <Button variant="ghost" icon={ExternalLink} onClick={() => openUrl(`https://replay.pokemonshowdown.com/${d.replays[0]}`)}>Watch a replay</Button>}
        <Button variant="ghost" onClick={onClose}>Close</Button>
        {onUse && d && !d.error && <Button variant="primary" onClick={() => onUse(d)}>{useLabel}</Button>}</>}>
      {!d ? <Spinner /> : d.error ? <p>Could not load this team.</p> : (
        <>
          <p className="muted small">
            {d.n ? `Seen in ${d.n} public replays${d.decided ? `, won ${d.wins} of ${d.decided}` : ""}${d.max_rating ? `, best rating ${d.max_rating}` : ""}. ` : ""}
            {[...(d.tournaments || [])].sort((a, b) => (a.placing ?? 1e9) - (b.placing ?? 1e9) || b.wins - a.wins).slice(0, 3).map((r) => `${r.player}: ${r.wins}-${r.losses}${r.placing ? `, #${r.placing}` : ""} at ${r.name}`).join(" · ")}
            {!d.n && !(d.tournaments || []).length ? "Sample team." : ""}
            {!d.sets && " Moves, items and abilities below are the ones revealed in battle; training fills in the rest."}
          </p>
          <div className="libdetail">
            {(d.species || []).map((sp) => {
              const full = sets?.[sp];
              const rev = d.revealed?.[sp] || {};
              const top = (k) => Object.entries(rev[k] || {}).sort((a, b) => b[1] - a[1]).map(([v]) => v);
              const item = full?.item || top("item")[0];
              const moves = full?.moves || top("move").slice(0, 4);
              const ability = full?.ability || top("ability")[0];
              return (
                <div key={sp} className="libdetail__mon">
                  <PokeIcon species={sp} scale={2} />
                  <div>
                    <div className="libdetail__name">{sp}</div>
                    <div className="small"><ItemIcon item={item} /> {item || <span className="muted">item unknown</span>}</div>
                    <div className="small muted">{ability || "ability unknown"}</div>
                    <div className="small">{moves.length ? moves.join(" · ") : <span className="muted">no moves revealed</span>}</div>
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </Dialog>
  );
}

/** Convert a library team (detail) to editor sets: full sets, or what was revealed. */
export function libraryToSets(d) {
  const full = d.sets ? Object.fromEntries(d.sets.map((s) => [s.species || s.name, s])) : {};
  return (d.species || []).map((sp) => {
    if (full[sp]) {
      const s = full[sp];
      const out = { species: s.species || sp };
      for (const k of ["item", "ability", "nature", "teraType", "level"]) if (s[k]) out[k] = s[k];
      if (s.moves?.length) out.moves = s.moves;
      if (s.evs && Object.values(s.evs).some(Boolean)) out.evs = s.evs;
      return out;
    }
    const rev = d.revealed?.[sp] || {};
    const top = (k) => Object.entries(rev[k] || {}).sort((a, b) => b[1] - a[1]).map(([v]) => v);
    const out = { species: sp };
    if (top("item")[0]) out.item = top("item")[0];
    if (top("ability")[0]) out.ability = top("ability")[0];
    if (top("tera")[0]) out.teraType = top("tera")[0];
    const m = top("move").slice(0, 4);
    if (m.length) out.moves = m;
    return out;
  });
}
