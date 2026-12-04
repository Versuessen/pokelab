"""Build a game plan for one team from its logged battles + usage + damage calcs.

    plan = build(cfg, team_export, pilot="auto")

Writes data/plans/<team_key>.json (also the cache `plan --vs` reads) and returns
the dict. Rendering (Markdown / HTML / one-page cheat sheet) is in render.py.

Data selection ("pilot"):
  auto       battles piloted by the humanlike seat if there are >= 400 of them,
             otherwise every pilot (the plan says which)
  humanlike  only the evaluation.humanlike policy
  all        every pilot
  <policy>   one policy string, e.g. scripted
"""
from __future__ import annotations

import collections
import json
import math
import time
from pathlib import Path

from .. import db
from ..roles import to_id
from . import features as F
from . import rules as R

ROOT = Path(__file__).resolve().parents[2]
PLAN_DIR = ROOT / "data" / "plans"
MIN_LEAD_N = 10            # battles before a lead gets a win rate in the preview table
N_THREATS_TABLE = 25
N_THREATS_SHEET = 15
N_THREATS_CACHE = 80       # answers precomputed for `plan --vs`
N_DIGEST = 150             # likely-set digests precomputed for `plan --vs`
AUTO_MIN_HUMANLIKE = 400


def _wilson(w, n):
    return R.wilson(w, n)


def _pct(x):
    return round(100 * x, 1)


def select_battles(con, key: str, pilot: str, humanlike: str) -> tuple[list[dict], str]:
    counts = F.pilot_counts(con, key)
    if pilot == "auto":
        if counts.get(humanlike, 0) >= AUTO_MIN_HUMANLIKE:
            return F.load(con, key, [humanlike]), f"humanlike pilot {humanlike}"
        mix = ", ".join(f"{p} {n}" for p, n in sorted(counts.items(), key=lambda kv: -kv[1]))
        return F.load(con, key), (f"all pilots ({mix}); fewer than {AUTO_MIN_HUMANLIKE} "
                                  f"battles with the humanlike pilot {humanlike}")
    if pilot == "humanlike":
        return F.load(con, key, [humanlike]), f"humanlike pilot {humanlike}"
    if pilot == "all":
        return F.load(con, key), "all pilots"
    return F.load(con, key, [pilot]), f"pilot {pilot}"


# ------------------------------------------------------------------ identity
def identity(sets, dex, feats, con, key) -> dict:
    from ..roles import classify, mon_roles
    arch, evidence = classify(sets, dex)
    ids = [f["battle_id"] for f in feats]
    kos = collections.Counter()
    kos_win = collections.Counter()
    won = {f["battle_id"]: f["won"] for f in feats}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        for r in con.execute(
                f"SELECT battle_id, species, kos FROM mon_battle WHERE side='me' AND "
                f"battle_id IN ({','.join('?' * len(chunk))})", chunk):
            sp = F._canon(r[1], [s["species"] for s in sets])
            kos[sp] += r[2] or 0
            if won.get(r[0]):
                kos_win[sp] += r[2] or 0
    tot_win = sum(kos_win.values()) or 1
    mons = []
    for s in sets:
        sp = s["species"]
        mons.append({"species": sp, "item": s.get("item"), "ability": s.get("ability"),
                     "tera": s.get("teraType"), "moves": s.get("moves"),
                     "roles": sorted(mon_roles(s, dex)),
                     "ko_share_in_wins": round(kos_win[sp] / tot_win, 3),
                     "kos_per_battle": round(kos[sp] / max(len(feats), 1), 2)})
    setup = {m["species"] for m in mons if "setup" in m["roles"]}
    wincons = sorted(mons, key=lambda m: -(m["ko_share_in_wins"]
                                           + (0.1 if m["species"] in setup else 0)))[:2]
    return {"archetype": arch, "evidence": evidence, "mons": mons,
            "win_conditions": [m["species"] for m in wincons]}


# ------------------------------------------------------------------ preview table
def lead_stats(fs: list[dict], team: list[str]) -> dict:
    out = {}
    base = sum(f["won"] for f in fs) / len(fs) if fs else 0.5
    for sp in F.lead_options(fs, team):
        arm = [f["won"] for f in fs if f["my_lead"] == sp]
        n, w = len(arm), sum(arm)
        lo, hi = _wilson(w, n) if n else (0.0, 1.0)
        post = (w + 10 * base) / (n + 10)            # shrunk toward this scope's average
        out[sp] = {"n": n, "w": w, "wr": w / n if n else None, "lo": lo, "hi": hi,
                   "post": post}
    return out


def preview_table(feats, team, threats, rules) -> list[dict]:
    rows = []
    scopes = [(f"vs {t}", [f for f in feats if t in f["opp_team"]], t) for t in threats]
    arches = collections.Counter(f["opp_archetype"] for f in feats)
    scopes += [(f"vs {a}", [f for f in feats if f["opp_archetype"] == a], None)
               for a, _ in arches.most_common() if a != "unknown"]
    surv = [r for r in rules if r.survives and r.family == "alive" and r.diff > 0]
    for label, fs, threat in scopes:
        ls = lead_stats(fs, team)
        ok = {sp: v for sp, v in ls.items() if v["n"] >= MIN_LEAD_N}
        # a recommendation needs a comparison: at least 3 leads with data
        best = max(ok, key=lambda sp: ok[sp]["post"]) if len(ok) >= 3 else None
        scope_name = (f"vs teams with {threat}" if threat else label)
        lead_rules = [r for r in rules if r.family == "lead" and r.scope == scope_name
                      and best and r.subjects[:1] == [best]]
        lead_sig = bool(lead_rules and lead_rules[0].survives and lead_rules[0].diff > 0)
        keep = sorted([r for r in surv if r.scope == scope_name], key=lambda r: -r.diff)
        rows.append({"scope": label, "threat": threat, "battles": len(fs),
                     "wr": sum(f["won"] for f in fs) / len(fs) if fs else None,
                     "lead": best, "lead_stats": ls, "lead_significant": lead_sig,
                     "lead_rule": lead_rules[0].as_dict() if lead_rules else None,
                     "keep": ({"species": keep[0].subjects[0], "diff": keep[0].diff,
                               "lo": keep[0].lo, "hi": keep[0].hi, "q": keep[0].q,
                               "turn": keep[0].text.rsplit(" ", 1)[-1]} if keep else None)})
    return rows


# ------------------------------------------------------------------ cheat sheet
def _answer_score(mine, theirs, my_spe, th_spe) -> tuple[int, str]:
    if not mine or not theirs:
        return 0, "no calc"
    faster = my_spe > th_spe
    ohko, twohko = mine["min"] >= 100, mine["min"] >= 50
    survives, comfy = theirs["max"] < 100, theirs["max"] < 50
    if ohko and faster:
        return 6, "outspeeds and OHKOs"
    if ohko and survives:
        return 5, "survives a hit and OHKOs"
    if twohko and faster and survives:
        return 4, "outspeeds, 2HKOs, survives"
    if twohko and comfy:
        return 4, "takes < 50% and 2HKOs"
    if theirs["max"] < 34:
        return 3, "walls it (takes < 34%)"
    if twohko and survives:
        return 2, "trades: 2HKOs, survives one hit"
    if ohko:
        return 1, "OHKOs but is outsped and KO'd first"
    return 0, "no good answer"


def empirical_duels(con, feats, team) -> dict:
    """{(my species, threat): {"ko": n, "kod": n}} from per-mon telemetry."""
    ids = [f["battle_id"] for f in feats]
    out = collections.defaultdict(lambda: {"ko": 0, "kod": 0})
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        q = (f"SELECT side, species, fainted_to_species FROM mon_battle WHERE fainted=1 AND "
             f"fainted_to_species IS NOT NULL AND battle_id IN ({','.join('?' * len(chunk))})")
        for side, sp, by in con.execute(q, chunk):
            if side == "opp":
                out[(F._canon(by, team), sp)]["ko"] += 1
            else:
                out[(F._canon(sp, team), by)]["kod"] += 1
    return out


def cheat_sheet(sets, threat_sets, duel, emp) -> list[dict]:
    team = [s["species"] for s in sets]
    out = []
    for j, ts in enumerate(threat_sets):
        th = ts["species"]
        ans = []
        for i, sp in enumerate(team):
            cell = duel["pairs"][i][j]
            if cell is None:
                continue
            sc, why = _answer_score(cell["mine"], cell["theirs"], duel["spe_team"][i],
                                    duel["spe_threats"][j])
            e = emp.get((sp, th)) or emp.get((sp, th.split("-")[0])) or {"ko": 0, "kod": 0}
            disagree = e["kod"] >= 20 and e["kod"] > 2 * max(e["ko"], 1) and sc >= 3
            if disagree:
                why += f" (but logs: KO'd by it {e['kod']}x vs {e['ko']}x)"
                sc = min(sc, 2)
            ans.append({"species": sp, "score": sc, "why": why, "logs_disagree": disagree,
                        "mine": cell["mine"], "theirs": cell["theirs"],
                        "my_speed": duel["spe_team"][i], "ko": e["ko"], "kod": e["kod"]})
        ans.sort(key=lambda a: (-a["score"], -(a["mine"]["min"] if a["mine"] else 0)
                                + (a["theirs"]["max"] if a["theirs"] else 0)))
        out.append({"threat": th, "set": {k: ts.get(k) for k in
                                          ("item", "ability", "nature", "teraType", "moves",
                                           "evs")},
                    "speed": duel["spe_threats"][j], "answers": ans})
    return out


# ------------------------------------------------------------------ usage digest
def digest(u, sd, fmt, species: list[str]) -> dict:
    keys = {"Items": "items", "Abilities": "abilities", "Moves": "moves",
            "Tera Types": "types"}
    raw = {sp: {k: sorted(u.dist(sp, k).items(), key=lambda kv: -kv[1])[:6] for k in keys}
           for sp in species}
    names = {}
    for k, kind in keys.items():
        ids = {i for sp in raw for i, _ in raw[sp][k]}
        names[k] = sd.names(fmt, kind, sorted(ids)) if ids else {}
    out = {}
    for sp in species:
        d = {"usage": round(u.usage(sp), 4)}
        for k in keys:
            d[k.lower().replace(" ", "_")] = [[names[k].get(i) or i, round(p, 3)]
                                              for i, p in raw[sp][k]]
        sprd = sorted(u.dist(sp, "Spreads").items(), key=lambda kv: -kv[1])[:2]
        d["spreads"] = [[s, round(p, 3)] for s, p in sprd]
        out[sp] = d
    return out


# ------------------------------------------------------------------ build
def build(cfg, export: str, pilot: str = "auto", q: float = 0.10, log=print) -> dict:
    from .. import teams as teamlib
    from .. import usage as usage_mod
    from ..calc import Calc
    from ..roles import DexCache
    from ..sdtools import ShowdownTools
    from ..session import team_key
    from ..synth import Synthesizer
    t0 = time.time()
    export = teamlib.normalize_export(export)
    key = team_key(export)
    fmt = cfg["battle_format"]
    con = db.connect(cfg.path_of("storage.db"))
    F.refresh(con, key, log=log)
    humanlike = str((cfg.get("evaluation") or {}).get("humanlike") or "metamon:Abra")
    feats, data_label = select_battles(con, key, pilot, humanlike)
    if not feats:
        raise RuntimeError(f"no logged battles for team {key}. Play some first, e.g. "
                           f"`pokelab plan collect --budget 2h` (humanlike pilot vs the pool)")
    cutoff = int(cfg.get("usage.cutoff") or 1500)
    try:
        u = usage_mod.load(fmt, cutoff, log=log)
    except Exception as exc:
        # Formats too new for Smogon's monthly statistics: how the format is
        # played according to the team library (public replays).
        from ..autotrain import library_usage
        u = library_usage(fmt)
        if u is None:
            raise RuntimeError(f"no usage statistics for {fmt} yet ({exc}), and too few "
                               "public replays in the team library") from exc
        log(f"[plan] no Smogon usage stats for {fmt}; using the team library "
            f"({u.battles} team appearances in public replays)")
    meta_threats = list(u.species)
    seen = collections.Counter(s for f in feats for s in f["opp_team"])
    table_threats = [t for t in meta_threats if seen.get(t, 0)][:N_THREATS_TABLE]
    with ShowdownTools(cfg) as sd:
        sets = sd.import_text(export)
        team = [s["species"] for s in sets]
        dex = DexCache(sd, fmt)
        rules = R.mine(feats, team, table_threats, q=q)
        ident = identity(sets, dex, feats, con, key)
        syn = Synthesizer(u, sd, fmt, seed=1)
        emp = empirical_duels(con, feats, team)
        # threats for the sheet: top usage + what actually KO'd us most
        killers = collections.Counter()
        for (mine, th), v in emp.items():
            killers[th] += v["kod"]
        sheet_threats = list(dict.fromkeys(
            meta_threats[:N_THREATS_SHEET]
            + [k for k, _ in killers.most_common(5) if k in u.data]))
        cache_threats = list(dict.fromkeys(sheet_threats + meta_threats[:N_THREATS_CACHE]))
        threat_sets = []
        for t in cache_threats:
            try:
                threat_sets.append(syn.modal_set(t))
            except Exception:  # noqa: BLE001  (species without usable set data)
                pass
        champions = "champions" in fmt
        with Calc(cfg) as calc:
            duel = calc.duel(sets, threat_sets, champions=champions)
        sheet_all = cheat_sheet(sets, threat_sets, duel, emp)
        dig = digest(u, sd, fmt, meta_threats[:N_DIGEST])
    sheet = [s for s in sheet_all if s["threat"] in sheet_threats]
    preview = preview_table(feats, team, table_threats, rules)
    # Since v2.1 the scripted pilot chooses its lead (and, in pick formats, its
    # Pokémon) from the matchup at team preview, so no pilot picks at random.
    rnd = 0.0
    plan = {
        "team_key": key, "format": fmt, "export": export, "team": team,
        "built_at": time.strftime("%Y-%m-%d %H:%M"), "build_s": round(time.time() - t0, 1),
        "data": {"battles": len(feats), "label": data_label,
                 "pilots": dict(collections.Counter(f["pilot"] for f in feats)),
                 "opp_policies": dict(collections.Counter(f["opp_policy"] for f in feats)),
                 "wins": sum(f["won"] for f in feats), "usage": u.key,
                 "lead_random_share": round(rnd, 3),
                 "lead_assignment": (f"random in {rnd*100:.0f}% of these battles (the scripted "
                                     "pilot picks leads uniformly), so lead comparisons are "
                                     "close to a randomized experiment" if rnd >= 0.9 else
                                     f"chosen by the pilot in {100 - rnd*100:.0f}% of battles, "
                                     "so lead comparisons are observational")},
        "identity": ident,
        "preview": preview,
        "sheet": sheet,
        "answers_cache": {s["threat"]: s for s in sheet_all},
        "digest": dig,
        "rules": {"q": q, "tested": len(rules), "survivors": [r.as_dict() for r in rules
                                                             if r.survives],
                  "summary": R.describe_family(rules, q), "min_arm": R.MIN_ARM},
        "battles": [[f["opp_team"], f["my_lead"], f["won"], f["opp_archetype"]]
                    for f in feats],
    }
    PLAN_DIR.mkdir(parents=True, exist_ok=True)
    (PLAN_DIR / f"{key}.json").write_text(json.dumps(plan), encoding="utf-8")
    log(f"[plan] {key}: {len(feats)} battles, {plan['rules']['summary']}; "
        f"built in {plan['build_s']} s")
    return plan


def load_plan(key_or_path: str) -> dict:
    p = Path(key_or_path)
    if not p.suffix:
        p = PLAN_DIR / f"{key_or_path}.json"
    return json.loads(p.read_text(encoding="utf-8"))


__all__ = ["build", "load_plan", "PLAN_DIR"]
_ = (math, to_id)
