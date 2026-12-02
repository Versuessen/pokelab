"""The opponent field: real sample teams + cohesive synthetic teams, weighted.

The headline metric is the expected win rate against the field, where each
team's weight is its archetype's estimated share of the ladder divided by the
number of field teams of that archetype. It is not a plain average over a
folder of files, so twenty balance teams and one rain team no longer count
twenty to one.

Where the archetype shares come from: PokeLab synthesizes a large sample of
teams from the co-occurrence model (synth.py), classifies each with the
role rules (roles.py), and uses the resulting frequencies. This is a MODELLED
estimate of the ladder's archetype mix, not an observed one (Smogon does not
publish archetype usage), and every report says so. Without usage stats (e.g.
Champions OU, which has none yet), each real sample team gets equal weight.

Hold-out: teams are split per archetype (stratified) with a fixed seed. Search
never sees hold-out teams; confirmation runs use only them.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .roles import ARCHETYPES, DexCache, classify

ROOT = Path(__file__).resolve().parent.parent


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class FieldTeam:
    idx: int
    name: str
    source: str            # "pkmn" | "synthetic"
    archetype: str
    sets: list
    export: str
    team_id: str = ""
    weight: float = 0.0
    holdout: bool = False
    path: str = ""
    author: str = ""


@dataclass
class Field:
    field_id: str
    format: str
    teams: list[FieldTeam]
    shares: dict[str, float]          # archetype -> estimated ladder share
    share_source: str                 # "modelled from usage" | "equal per sample team"
    meta: dict = dc_field(default_factory=dict)

    def split(self, holdout: bool) -> list[FieldTeam]:
        return [t for t in self.teams if t.holdout == holdout]


# ------------------------------------------------------------------ build
def build(cfg, fmt: str | None = None, n_synth: int = 40, seed: int = 7,
          holdout_frac: float = 0.25, cutoff: int | None = None,
          estimate_n: int = 600, min_share_for_quota: float = 0.03,
          log=print) -> Field:
    from . import usage as usage_mod
    from .sdtools import ShowdownTools
    from .synth import Synthesizer

    fmt = fmt or cfg["battle_format"]
    cutoff = int(cutoff or cfg.get("meta.cutoff", 1500))
    rng = random.Random(seed)
    with ShowdownTools(cfg) as sd:
        dex = DexCache(sd, fmt)

        # 1) real sample teams (validated, classified)
        real_raw, fetched = usage_mod.fetch_sample_teams(fmt, log=log)
        real: list[FieldTeam] = []
        rejected_real = []
        for t in real_raw:
            sets = t.get("data") or []
            probs = sd.validate(fmt, sets)
            if probs:
                rejected_real.append((t.get("name"), probs[:2]))
                continue
            arch, _ = classify(sets, dex)
            real.append(FieldTeam(0, t.get("name") or "sample", "pkmn", arch, sets,
                                  sd.export(sets), author=t.get("author") or ""))
        log(f"[field] {len(real)} real sample teams valid for {fmt} "
            f"({len(rejected_real)} rejected) from the pkmn teams API")

        # 2) usage stats -> modelled archetype shares + cohesive synthetic teams
        try:
            u = usage_mod.load(fmt, cutoff, log=log)
        except Exception as exc:
            u = None
            log(f"[field] no usage stats for {fmt} ({exc}); field = sample teams only, "
                "equal weights")
        synth: list[FieldTeam] = []
        synth_report = {}
        if u is not None:
            syn = Synthesizer(u, sd, fmt, seed=seed)
            est = Counter()
            for _ in range(estimate_n):        # unvalidated: classification only
                sets = [syn.mon_set(s) for s in syn.species_team()]
                est[classify(sets, dex)[0]] += 1
            shares = {a: est[a] / estimate_n for a in ARCHETYPES if est[a]}
            share_source = (f"modelled: {estimate_n} teams sampled from {u.key} "
                            "co-occurrence, classified by roles.py")
            # quotas proportional to share; >= 2 per non-trivial archetype so
            # both search and hold-out contain it
            quota = {a: max(2 if p >= min_share_for_quota else 0, round(p * n_synth))
                     for a, p in shares.items()}
            have = Counter()
            tries = 0
            while any(have[a] < q for a, q in quota.items()) and tries < n_synth * 40:
                tries += 1
                sets = syn.team()
                if sets is None:
                    continue
                arch, _ = classify(sets, dex)
                if have[arch] >= quota.get(arch, 0):
                    continue
                have[arch] += 1
                synth.append(FieldTeam(0, f"synth-{arch.replace(' ', '')}-{have[arch]}",
                                       "synthetic", arch, sets, sd.export(sets)))
            synth_report = syn.report.as_dict()
            synth_report["kept_for_quotas"] = len(synth)
            synth_report["quota"] = dict(quota)
            missing = {a: q - have[a] for a, q in quota.items() if have[a] < q}
            if missing:
                log(f"[field] could not fill archetype quotas: {missing}")
        else:
            counts = Counter(t.archetype for t in real)
            shares = {a: c / max(len(real), 1) for a, c in counts.items()}
            share_source = "equal per sample team (no usage stats for this format)"

        # 3) re-validate everything once more as a guard (acceptance: 100%)
        teams = real + synth
        for t in teams:
            assert not sd.validate(fmt, t.sets), f"invalid team slipped into field: {t.name}"

    # 4) stratified hold-out split
    by_arch = defaultdict(list)
    for t in teams:
        by_arch[t.archetype].append(t)
    for arch, ts in by_arch.items():
        rng.shuffle(ts)
        if len(ts) >= 2:
            k = max(1, round(len(ts) * holdout_frac))
            for t in ts[:k]:
                t.holdout = True

    # 5) weights per split: archetype share / teams of that archetype in split
    for hold in (False, True):
        split = [t for t in teams if t.holdout == hold]
        counts = Counter(t.archetype for t in split)
        covered = sum(shares.get(a, 0) for a in counts)
        for t in split:
            t.weight = shares.get(t.archetype, 0) / counts[t.archetype] / covered if covered else 0

    from .teams import normalize_export
    for i, t in enumerate(teams):
        t.idx = i
        t.export = normalize_export(t.export)
        t.team_id = hashlib.sha256(t.export.encode()).hexdigest()[:12]

    meta = {
        "format": fmt, "seed": seed, "holdout_frac": holdout_frac,
        "usage": None if u is None else {"key": u.key, "month": u.month, "cutoff": u.cutoff,
                                         "battles": u.battles},
        "sample_teams": {"source": usage_mod.PKMN_TEAMS.format(fmt=fmt), "fetched_at": fetched,
                         "valid": len(real), "rejected": rejected_real},
        "synthesis": synth_report,
    }
    vh = hashlib.sha256(json.dumps([meta, [t.team_id for t in teams]], sort_keys=True,
                                   default=str).encode()).hexdigest()[:8]
    month = u.month if u is not None else "nousage"
    fid = f"{fmt}-{month}-{cutoff if u is not None else 0}-{vh}"
    f = Field(fid, fmt, teams, shares, share_source, meta)
    save(cfg, f)
    return f


# ------------------------------------------------------------------ storage
def field_dir(cfg, field_id: str) -> Path:
    return ROOT / "teams" / "fields" / field_id


def save(cfg, f: Field) -> None:
    con = db.connect(cfg.path_of("storage.db"))
    d = field_dir(cfg, f.field_id)
    d.mkdir(parents=True, exist_ok=True)
    for t in f.teams:
        slug = re.sub(r"[^a-z0-9]+", "_", t.name.lower()).strip("_")[:30]
        p = d / f"{t.idx:03d}_{t.source}_{slug}.txt"
        p.write_text(t.export, encoding="utf-8")
        t.path = str(p)
    con.execute("INSERT OR REPLACE INTO fields (field_id, format, created_at, shares_json, "
                "share_source, meta_json) VALUES (?,?,?,?,?,?)",
                (f.field_id, f.format, _now(), json.dumps(f.shares), f.share_source,
                 json.dumps(f.meta, default=str)))
    con.execute("DELETE FROM field_teams WHERE field_id=?", (f.field_id,))
    for t in f.teams:
        con.execute("INSERT INTO field_teams (field_id, idx, team_id, name, source, author, "
                    "archetype, weight, holdout, path) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (f.field_id, t.idx, t.team_id, t.name, t.source, t.author, t.archetype,
                     t.weight, int(t.holdout), t.path))


def load(cfg, field_id: str = "latest", fmt: str | None = None) -> Field:
    con = db.connect(cfg.path_of("storage.db"))
    if field_id in ("", "latest", None):
        row = con.execute("SELECT * FROM fields WHERE format=? ORDER BY created_at DESC LIMIT 1",
                          (fmt or cfg["battle_format"],)).fetchone()
    else:
        row = con.execute("SELECT * FROM fields WHERE field_id=?", (field_id,)).fetchone()
    if row is None:
        raise RuntimeError(f"no field {field_id!r} for {fmt or cfg['battle_format']}: "
                           "run `pokelab build-field` first")
    teams = []
    for r in con.execute("SELECT * FROM field_teams WHERE field_id=? ORDER BY idx",
                         (row["field_id"],)):
        export = Path(r["path"]).read_text(encoding="utf-8") if Path(r["path"]).exists() else ""
        teams.append(FieldTeam(r["idx"], r["name"], r["source"], r["archetype"], [], export,
                               r["team_id"], r["weight"], bool(r["holdout"]), r["path"],
                               r["author"] or ""))
    return Field(row["field_id"], row["format"], teams, json.loads(row["shares_json"]),
                 row["share_source"], json.loads(row["meta_json"]))


# ------------------------------------------------------------------ report
def report_md(f: Field) -> str:
    L = [f"# Opponent field `{f.field_id}`", ""]
    m = f.meta
    us = m.get("usage")
    L.append(f"- Format: `{f.format}`")
    if us:
        L.append(f"- Usage stats: Smogon chaos `{us['key']}` ({us['battles']:,} battles)")
    st = m.get("sample_teams", {})
    L.append(f"- Real teams: {st.get('valid', 0)} from {st.get('source')} "
             f"(fetched {st.get('fetched_at') or 'n/a'}); {len(st.get('rejected') or [])} "
             "rejected by the validator")
    sy = m.get("synthesis") or {}
    if sy:
        L.append(f"- Synthetic teams: {sy.get('attempted')} synthesized "
                 f"({sy.get('valid_first_try')} legal first try, {sy.get('repaired')} "
                 f"repaired, {sy.get('discarded')} discarded as illegal); "
                 f"{sy.get('kept_for_quotas', 0)} kept to fill the archetype quotas. "
                 "**Every team in the field passed the Showdown validator.**")
    L.append(f"- Archetype shares: {f.share_source}. *Heuristic classification; a "
             "modelled share, not an observed one.*")
    L.append(f"- Hold-out: {len(f.split(True))} teams (stratified by archetype, seed "
             f"{m.get('seed')}); search: {len(f.split(False))} teams")
    L += ["", "## Archetype weights", "",
          "| archetype | est. ladder share | real | synthetic | search | hold-out | "
          "weight per search team |", "|---|---:|---:|---:|---:|---:|---:|"]
    by = defaultdict(list)
    for t in f.teams:
        by[t.archetype].append(t)
    for a in sorted(set(f.shares) | set(by), key=lambda a: -f.shares.get(a, 0)):
        ts = by.get(a, [])
        srch = [t for t in ts if not t.holdout]
        L.append(f"| {a} | {f.shares.get(a, 0)*100:.1f}% | "
                 f"{sum(t.source == 'pkmn' for t in ts)} | "
                 f"{sum(t.source == 'synthetic' for t in ts)} | {len(srch)} | "
                 f"{len(ts) - len(srch)} | {(srch[0].weight*100 if srch else 0):.2f}% |")
    uncovered = [a for a in f.shares if a not in by]
    if uncovered:
        L.append(f"\nNot represented (weight redistributed): {', '.join(uncovered)}")
    L += ["", "## Teams", "", "| # | team | source | archetype | split | weight |",
          "|---:|---|---|---|---|---:|"]
    for t in f.teams:
        L.append(f"| {t.idx} | {t.name}{' by ' + t.author if t.author else ''} | {t.source} | "
                 f"{t.archetype} | {'hold-out' if t.holdout else 'search'} | "
                 f"{t.weight*100:.2f}% |")
    return "\n".join(L) + "\n"


def weighted_win_rate(rows: list[dict]) -> tuple[float, float, float] | None:
    """(mean, lo, hi) of sum_i w_i * p_i with a normal-approximation 95% CI.

    rows: [{weight, wins, n}]. Weights are renormalised over teams that have
    battles. p_i uses the (wins+1)/(n+2) estimate only inside the variance,
    so a 0/10 matchup still contributes uncertainty.
    """
    rows = [r for r in rows if r.get("n")]
    tot = sum(r["weight"] for r in rows)
    if not rows or tot <= 0:
        return None
    mean = var = 0.0
    for r in rows:
        w = r["weight"] / tot
        p = r["wins"] / r["n"]
        ps = (r["wins"] + 1) / (r["n"] + 2)
        mean += w * p
        var += w * w * ps * (1 - ps) / r["n"]
    half = 1.959964 * var ** 0.5
    return mean, max(0.0, mean - half), min(1.0, mean + half)
