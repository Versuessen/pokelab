"""Humanized evaluation of finalist teams (session mode "humanize").

For each team, two arms play the SAME opponents:

  humanlike   my seat = a sampling, mid-ladder policy (default metamon:Abra,
              ~50 % GXE vs humans): roughly how the team does when YOU pilot it
  ceiling     my seat = the strongest engine (default metamon:Kakuna, ~71 %)

Opponents come from a named, versioned pool (config/pools/), drawn by pool
weight, and opponent TEAMS from the hold-out split of the field, by field
weight. Each draw (opponent team, opponent policy) is played once per arm with
the same number of battles; the two jobs share a pair_group, so the gap is a
PAIRED difference and opponent luck cancels.

Reported per team:
  humanlike win rate  [95 % CI], n
  ceiling win rate    [95 % CI], n
  gap = ceiling - humanlike, paired, [95 % CI]   (smaller = more forgiving)
  verdict: forgiving / needs precise play / unclear
  humanlike win rate per opponent policy (with n)

Teams are evaluated round-robin, so at any stopping point every team has the
same number of draws.
"""
from __future__ import annotations

import math

from .session import Mode, Session

HUM_DEFAULTS = {
    "battles_per_draw": 2,          # per arm, per (opponent team, opponent policy) draw
    "draws_per_round": 2,           # per team, per planning round
    "forgiving_gap": 0.05,          # gap CI entirely below this -> "forgiving"
    "precise_gap": 0.05,            # gap CI entirely above this -> "needs precise play"
    "max_draws": 400,               # per team; the budget usually ends it first
}


def wilson(w: int, n: int, z: float = 1.96) -> tuple[float, float, float]:
    if not n:
        return float("nan"), 0.0, 1.0
    p = w / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, max(0.0, c - h), min(1.0, c + h)


T975 = {1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31, 9: 2.26,
        10: 2.23, 12: 2.18, 15: 2.13, 20: 2.09, 25: 2.06, 30: 2.04, 40: 2.02, 60: 2.00,
        120: 1.98}
MIN_PAIRS = 10          # below this a gap is shown without CI and no verdict is given


def t975(df: int) -> float:
    if df <= 0:
        return float("inf")
    for k in sorted(T975):
        if df <= k:
            return T975[k]
    return 1.96


def paired_gap(pairs: list[tuple[float, float]]):
    """Mean of (ceiling - humanlike) over paired draws with a t-based 95 % CI.

    Each draw's difference is bounded in [-1, 1]; with very few draws the
    sample SD can be 0 (e.g. two identical draws), which would print as a
    zero-width interval. The SD is therefore floored at that of a single
    battle pair under a 50 % win rate per arm (sqrt(0.5) / sqrt(k) with k=2),
    which only matters for tiny samples."""
    d = [c - h for h, c in pairs]
    n = len(d)
    if n < 2:
        return (d[0] if d else float("nan")), float("-inf"), float("inf"), n
    m = sum(d) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in d) / (n - 1))
    sd = max(sd, 0.5)
    se = sd / math.sqrt(n)
    t = t975(n - 1)
    return m, max(-1.0, m - t * se), min(1.0, m + t * se), n


class HumanizeMode(Mode):

    def __init__(self, s: Session):
        super().__init__(s)
        self.p = {**HUM_DEFAULTS, **self.p}
        from .pools import from_dict
        st = s.state
        self.pool = from_dict(st["pool"]) if st.get("pool") else None
        self.human = st["humanlike"]
        self.ceiling = st["ceiling"]
        self.opps, self.w = s.opponents(True)          # hold-out split

    def summary(self) -> dict:
        return {"teams": len(self.s.state.get("teams", [])),
                "draws": self.s.state.get("draws", 0)}

    def _draw_opp_policy(self) -> str:
        if self.pool is None:
            return self.s.cfg.get("engines.opp_seat")
        m = self.s.rng.choices(self.pool.members, [x.weight for x in self.pool.members])[0]
        return str(m.policy)

    def plan(self, workers: int) -> list[dict] | None:
        st = self.s.state
        teams = st.get("teams") or []
        if not teams or st.get("draws", 0) >= int(self.p["max_draws"]):
            st["phase"] = "done"
            return None
        k = int(self.p["battles_per_draw"])
        jobs = []
        for _ in range(int(self.p["draws_per_round"])):
            for t in teams:
                opp = self.s.pick_opponent(self.w)
                pol = self._draw_opp_policy()
                g = f"d{st.get('draws', 0)}-{t['key']}"
                for arm, mine in (("human", self.human), ("ceiling", self.ceiling)):
                    jobs.append({"purpose": arm, "cand": t["key"], "opp": opp, "k": k,
                                 "group": g, "my_engine": mine, "opp_engine": pol})
            st["draws"] = st.get("draws", 0) + 1
        st["phase"] = "playing"
        return jobs


def team_result(s: Session, key: str, p: dict | None = None) -> dict:
    """Humanlike / ceiling / paired gap for one team of a humanize session."""
    p = {**HUM_DEFAULTS, **(p or {})}
    rows = s.con.execute(
        "SELECT j.purpose arm, j.pair_group g, j.opp_engine pol, COUNT(b.battle_id) n, "
        "COALESCE(SUM(b.won),0) w FROM session_jobs j LEFT JOIN battles b ON b.job_id=j.job_id "
        "WHERE j.session_id=? AND j.candidate_key=? AND j.purpose IN ('human','ceiling') "
        "GROUP BY j.job_id", (s.id, key)).fetchall()
    arms = {"human": [0, 0], "ceiling": [0, 0]}
    groups: dict[str, dict] = {}
    by_pol: dict[str, list[int]] = {}
    for r in rows:
        arms[r["arm"]][0] += r["w"]
        arms[r["arm"]][1] += r["n"]
        if r["n"]:
            groups.setdefault(r["g"], {})[r["arm"]] = r["w"] / r["n"]
        if r["arm"] == "human":
            bp = by_pol.setdefault(r["pol"] or "?", [0, 0])
            bp[0] += r["w"]
            bp[1] += r["n"]
    pairs = [(g["human"], g["ceiling"]) for g in groups.values()
             if "human" in g and "ceiling" in g]
    gap = paired_gap(pairs)
    h, c = wilson(*arms["human"]), wilson(*arms["ceiling"])
    if gap[3] < MIN_PAIRS:
        verdict = f"too few draws ({gap[3]}/{MIN_PAIRS})"
    elif gap[2] < float(p["forgiving_gap"]):
        verdict = "forgiving"
    elif gap[1] > float(p["precise_gap"]):
        verdict = "needs precise play"
    else:
        verdict = "unclear (CI too wide)"
    return {"key": key, "pairs": pairs,
            "human": {"wr": h[0], "lo": h[1], "hi": h[2], "n": arms["human"][1]},
            "ceiling": {"wr": c[0], "lo": c[1], "hi": c[2], "n": arms["ceiling"][1]},
            "gap": {"mean": gap[0], "lo": gap[1], "hi": gap[2], "pairs": gap[3]},
            "verdict": verdict,
            "human_by_policy": {k: {"wins": v[0], "n": v[1]} for k, v in by_pol.items()}}


def status_lines(s: Session) -> list[str]:
    st = s.state
    L = []
    pool = st.get("pool")
    if pool:
        L.append(f"  opponent pool {pool['ident']} (weights {pool['weights_basis']}; "
                 f"from config/pools/{pool['name']}.yaml):")
        for m in pool["members"]:
            g = f", ~{m['gxe']*100:.0f}% GXE" if m.get("gxe") else ""
            L.append(f"    {m['weight']*100:5.1f}%  {m['policy']:<28} {m['name']}{g}")
    L.append(f"  my seat: humanlike = {st['humanlike']} | ceiling = {st['ceiling']}")
    L.append("  opponents: hold-out split of the field, by field weight")
    L.append(f"  {'team':<34} {'humanlike':>20} {'ceiling':>20} {'gap (paired)':>22}  verdict")
    for t in st.get("teams", []):
        r = team_result(s, t["key"])
        h, c, g = r["human"], r["ceiling"], r["gap"]
        fmt = lambda a: (f"{a['wr']*100:4.1f}% [{a['lo']*100:2.0f}-{a['hi']*100:2.0f}] n={a['n']}"
                         if a["n"] else "-")
        gs = (f"{g['mean']*100:+5.1f} [{g['lo']*100:+.0f},{g['hi']*100:+.0f}] p={g['pairs']}"
              if g["pairs"] >= MIN_PAIRS else
              (f"{g['mean']*100:+5.1f} (p={g['pairs']}, no CI)" if g["pairs"] else "-"))
        L.append(f"  {t['label'][:34]:<34} {fmt(h):>20} {fmt(c):>20} {gs:>22}  {r['verdict']}")
        if len(t["label"]) > 34:
            L.append(f"    {t['label']}")
    allp = [pp for t in st.get("teams", []) for pp in team_result(s, t["key"])["pairs"]]
    if len(allp) >= MIN_PAIRS:
        g = paired_gap(allp)
        L.append(f"  {'all finalists (pooled)':<34} {'':>20} {'':>20} "
                 f"{g[0]*100:+5.1f} [{g[1]*100:+.0f},{g[2]*100:+.0f}] p={g[3]}")
    L.append("  gap = ceiling - humanlike win rate on the same opponent draws; small gap = the")
    L.append("  team does not need precise play to win (forgiving)")
    return L


def register():
    from . import session
    session.MODES["humanize"] = HumanizeMode


register()


def _label(export: str, prefix: str = "") -> str:
    from .generate import export_species
    sp = export_species(export)
    return (prefix + ": " if prefix else "") + ", ".join(x.split("-")[0] for x in sp)


def finalists(src: Session) -> list[tuple[str, str]]:
    """[(label, export)] of a finished session's finalists."""
    mode, st = src.row["mode"], src.state
    out = []
    if mode in ("build", "novel"):
        from .generate import export_species
        exps = [(t["key"], src.candidate_export(t["key"]))
                for t in st.get("final_result") or []]
        sets = [set(export_species(e)) for _, e in exps]
        common = set.intersection(*sets) if sets else set()
        for i, (k, e) in enumerate(exps, 1):
            rest = [x for x in export_species(e) if x not in common]
            lab = f"#{i} " + ", ".join(rest) + (f" (+{', '.join(sorted(common))})"
                                                  if common and i == 1 else "")
            out.append((lab, e))
    elif mode in ("optimize", "confirm"):
        orig = src.row.get("original_key")
        champ = src.row.get("champion_key") or st.get("incumbent") or st.get("champion")
        if orig:
            out.append(("original " + orig[:6], src.candidate_export(orig)))
        if champ and champ != orig:
            out.append(("champion " + champ[:6], src.candidate_export(champ)))
    if not out:
        raise ValueError(f"session {src.id} ({mode}) has no finalists yet")
    return out


def start_humanize(cfg, teams: list[tuple[str, str]], pool: str | None = None,
                   humanlike: str | None = None, ceiling: str | None = None,
                   parent: str | None = None, field_id: str | None = None,
                   budget_s=None, budget_battles=None, params=None, log=print) -> Session:
    from .pools import eval_seats
    seats = eval_seats(cfg, pool, humanlike, ceiling)
    from .engines import engine_available
    need = [str(seats.humanlike), str(seats.ceiling)]
    need += [str(m.policy) for m in (seats.pool.members if seats.pool else [])]
    missing = []
    for pol in dict.fromkeys(need):
        ok, why = engine_available(pol, cfg)
        if not ok:
            missing.append(f"{pol}: {why}")
    if missing:
        raise RuntimeError("humanize needs engines that are not available here:\n  "
                           + "\n  ".join(missing)
                           + "\nInstall them (bash setup/setup.sh --engines ...) or choose "
                             "another --pool / --humanlike / --ceiling.")
    if seats.pool is None:
        log("[humanize] no opponent pool configured (evaluation.pool); the opponent seat is "
            f"engines.opp_seat = {cfg.get('engines.opp_seat')}")
    sess = Session.create(cfg, "humanize", budget_s=budget_s, budget_battles=budget_battles,
                          params=params, field_id=field_id, parent=parent, log=log,
                          state={"phase": "init", "draws": 0,
                                 "pool": seats.pool.as_dict() if seats.pool else None,
                                 "humanlike": str(seats.humanlike),
                                 "ceiling": str(seats.ceiling)})
    recs = []
    for label, export in teams:
        k = sess.add_candidate(export, parent=None, change=f"finalist: {label}")
        if k not in {r["key"] for r in recs}:
            recs.append({"key": k, "label": label})
    sess.state["teams"] = recs
    sess.event("humanize", {"teams": recs, "seats": seats.as_dict()})
    sess.save()
    return sess


def report_markdown(s: Session) -> str:
    """Report section: humanlike vs ceiling per finalist (master prompt §4.3)."""
    st = s.state
    pct = lambda x: f"{x*100:.1f}%"
    L = [f"# Humanized evaluation: {s.id}", "",
         f"Format **{s.row['format']}** | field `{s.row['field_id']}` (hold-out split) | "
         f"{s.battles_played()} battles"
         + (f" | source session `{s.row['parent_session']}`" if s.row.get("parent_session") else ""),
         "", "## Who played", "",
         f"- **My seat, humanlike:** `{st['humanlike']}` (samples its actions)",
         f"- **My seat, ceiling:** `{st['ceiling']}` (strongest available engine)"]
    pool = st.get("pool")
    if pool:
        L += [f"- **Opponents:** pool `{pool['ident']}`; weights are "
              f"**{pool['weights_basis']}** (config/pools/{pool['name']}.yaml), not measured "
              "on the ladder", "", "| weight | policy | member | documented strength |",
              "|---:|---|---|---|"]
        for m in pool["members"]:
            note = m.get("note") or ""
            if len(note) > 70:
                note = note[:70].rsplit(" ", 1)[0] + "…"
            g = f"~{m['gxe']*100:.0f}% GXE vs humans" if m.get("gxe") else note
            L.append(f"| {m['weight']*100:.1f}% | `{m['policy']}` | {m['name']} | {g} |")
    else:
        L.append(f"- **Opponents:** `{s.row['opp_engine']}` (no pool configured)")
    L += ["", "## Humanlike vs ceiling", "",
          "| team | humanlike | ceiling | gap (ceiling − humanlike, paired) | verdict |",
          "|---|---|---|---|---|"]
    results = []
    for t in st.get("teams", []):
        r = team_result(s, t["key"])
        results.append((t, r))
        h, c, g = r["human"], r["ceiling"], r["gap"]
        cell = lambda a: (f"{pct(a['wr'])} [{pct(a['lo'])}–{pct(a['hi'])}], n={a['n']}"
                          if a["n"] else "–")
        gs = (f"{g['mean']*100:+.1f} pts [{g['lo']*100:+.1f}, {g['hi']*100:+.1f}], "
              f"{g['pairs']} paired draws" if g["pairs"] >= MIN_PAIRS else
              (f"{g['mean']*100:+.1f} pts ({g['pairs']} draws; CI needs {MIN_PAIRS})"
               if g["pairs"] else "–"))
        L.append(f"| {t['label']} | {cell(h)} | {cell(c)} | {gs} | {r['verdict']} |")
    allp = [pp for _, r in results for pp in r["pairs"]]
    if len(allp) >= MIN_PAIRS:
        g = paired_gap(allp)
        L.append(f"| **all finalists, pooled** | | | {g[0]*100:+.1f} pts [{g[1]*100:+.1f}, "
                 f"{g[2]*100:+.1f}], {g[3]} paired draws | |")
    L += ["", "### Humanlike win rate by opponent policy", "",
          "| team | " + " | ".join(f"`{m['policy']}`" for m in (pool or {}).get("members", []))
          + " |", "|---|" + "---|" * len((pool or {}).get("members", []))]
    for t, r in results:
        cells = []
        for m in (pool or {}).get("members", []):
            b = r["human_by_policy"].get(m["policy"])
            if b and b["n"]:
                p, lo, hi = wilson(b["wins"], b["n"])
                cells.append(f"{pct(p)} [{pct(lo)}–{pct(hi)}] n={b['n']}")
            else:
                cells.append("–")
        L.append(f"| {t['label']} | " + " | ".join(cells) + " |")
    L += ["", "## How to read this", "",
          "- **Humanlike** is the number to expect when a mid-ladder player pilots the "
          "team; it is the one to choose teams by.",
          "- **Gap** is how much a team gains from precise play. Both arms faced the *same* "
          "opponent teams and opponent policies (paired), so opponent luck cancels. "
          "A small gap means the team is **forgiving**.",
          f"- Verdicts need ≥{MIN_PAIRS} paired draws: *forgiving* = whole gap CI below "
          f"{HUM_DEFAULTS['forgiving_gap']*100:.0f} pts; *needs precise play* = whole CI above "
          f"{HUM_DEFAULTS['precise_gap']*100:.0f} pts; otherwise *unclear*.",
          "- All win rates are against these local bots and this modelled pool. They are "
          "not ladder predictions. Opponent teams are from the hold-out split, which the "
          "search that produced these teams never saw.",
          "- Intervals: Wilson 95 % for win rates; Student-t 95 % on the paired "
          "per-draw differences for the gap."]
    return "\n".join(L)


def write_report(cfg, s: Session) -> tuple:
    from .report import _html
    md = report_markdown(s)
    outdir = cfg.path_of("storage.reports")
    outdir.mkdir(parents=True, exist_ok=True)
    mdp, hp = outdir / f"{s.id}.md", outdir / f"{s.id}.html"
    mdp.write_text(md, encoding="utf-8")
    hp.write_text(_html(md, s.id), encoding="utf-8")
    return mdp, hp


class CollectMode(Mode):
    """Play one team with one pilot against a pool, across the WHOLE field, to
    gather battles for the strategy engine (game plan / rule mining). Not an
    evaluation: no team is selected from these battles."""

    def __init__(self, s: Session):
        super().__init__(s)
        from .pools import from_dict
        st = s.state
        self.pool = from_dict(st["pool"]) if st.get("pool") else None
        a, wa = s.opponents(False)
        b, wb = s.opponents(True)
        self.w = {**wa, **wb}

    def summary(self) -> dict:
        return {"team": self.s.state.get("team"), "pilot": self.s.state.get("pilot")}

    def plan(self, workers: int) -> list[dict] | None:
        st = self.s.state
        jobs = []
        for _ in range(max(2, workers * 2)):
            pol = (str(self.s.rng.choices(self.pool.members,
                                          [m.weight for m in self.pool.members])[0].policy)
                   if self.pool else self.s.cfg.get("engines.opp_seat"))
            jobs.append({"purpose": "collect", "cand": st["team"],
                         "opp": self.s.pick_opponent(self.w), "k": 2,
                         "my_engine": st["pilot"], "opp_engine": pol})
        return jobs


def start_collect(cfg, export: str, pilot: str | None = None, pool: str | None = None,
                  budget_s=None, budget_battles=None, log=print) -> Session:
    from .pools import eval_seats
    seats = eval_seats(cfg, pool, pilot)
    sess = Session.create(cfg, "collect", budget_s=budget_s, budget_battles=budget_battles,
                          log=log, state={"phase": "playing", "pilot": str(seats.humanlike),
                                          "pool": seats.pool.as_dict() if seats.pool else None})
    sess.state["team"] = sess.add_candidate(export, parent=None, change="plan data")
    sess.save()
    return sess


def _register_collect():
    from . import session
    session.MODES["collect"] = CollectMode


_register_collect()
