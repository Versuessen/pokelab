"""`pokelab plan --vs "six species"`: offline matchup lookup from a built plan.

Reads data/plans/<team>.json only. It imports nothing that can open a network
connection and never talks to a Showdown server: it is a study/prep tool for
before a game, not an in-battle assistant (master prompt §4.4, §5).
"""
from __future__ import annotations

import difflib
import json
import math
import re
from pathlib import Path

PLAN_DIR = Path(__file__).resolve().parents[2] / "data" / "plans"


def _id(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _base(s: str) -> str:
    return _id(s.split("-")[0])


def parse_six(text: str, known: list[str]) -> tuple[list[str], list[str]]:
    """Names from free text (commas, slashes, newlines or a Showdown paste) matched
    to known species. Returns (matched, unmatched)."""
    parts = []
    for line in re.split(r"[,/\n;|]+", text):
        line = line.strip()
        if not line or line.startswith(("-", "Ability", "EVs", "IVs", "Tera", "Level")) \
                or line.endswith("Nature"):
            continue
        name = line.split(" @ ")[0].strip()
        m = re.search(r"\(([^()]+)\)\s*$", re.sub(r"\s*\((M|F)\)\s*$", "", name))
        name = m.group(1) if m else re.sub(r"\s*\((M|F)\)\s*$", "", name)
        parts.append(name.replace("-*", ""))
    by_id = {_id(k): k for k in known}
    by_base: dict[str, str] = {}
    for k in known:
        by_base.setdefault(_base(k), k)
    out, miss = [], []
    for p in parts:
        k = by_id.get(_id(p)) or by_base.get(_id(p))
        if k is None:
            close = difflib.get_close_matches(_id(p), list(by_id), n=1, cutoff=0.75)
            k = by_id[close[0]] if close else None
        if k is None:
            miss.append(p)
            k = p
        if k not in out:
            out.append(k)
    return out[:6], miss


def _wilson(w: float, n: float, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = w / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(max(p * (1 - p) / n + z * z / (4 * n * n), 0.0)) / d
    return max(0.0, c - h), min(1.0, c + h)


def similar_leads(plan: dict, six: list[str]) -> dict:
    """Lead win rates in logged battles vs teams similar to `six`.

    Each battle is weighted by how many of the six its opponent team shared;
    only battles sharing >= k species count, k = 3 if that leaves >= 40 battles,
    else 2, else 1. Effective n = (sum w)^2 / sum w^2."""
    target = {_base(s) for s in six}
    scored = []
    for opp, lead, won, _arch in plan["battles"]:
        ov = len(target & {_base(s) for s in opp})
        if ov:
            scored.append((ov, lead, won))
    k = 3
    for k in (3, 2, 1):
        if sum(1 for s in scored if s[0] >= k) >= 40:
            break
    use = [s for s in scored if s[0] >= k]
    leads = {}
    for sp in plan["team"]:
        rows = [(ov, won) for ov, lead, won in use if lead == sp]
        sw = sum(ov for ov, _ in rows)
        sw2 = sum(ov * ov for ov, _ in rows)
        ww = sum(ov * won for ov, won in rows)
        n_eff = (sw * sw / sw2) if sw2 else 0.0
        wr = ww / sw if sw else None
        lo, hi = _wilson(wr * n_eff, n_eff) if sw else (0.0, 1.0)
        leads[sp] = {"wr": wr, "lo": lo, "hi": hi, "n": len(rows), "n_eff": round(n_eff, 1)}
    tot = sum(w for _, _, w in use)
    return {"k": k, "battles": len(use), "wr": (tot / len(use)) if use else None,
            "leads": leads}


def lookup(plan: dict, text: str) -> dict:
    known = sorted(set(plan["digest"]) | set(plan["answers_cache"])
                   | {s for b in plan["battles"] for s in b[0]})
    six, missing = parse_six(text, known)
    sim = similar_leads(plan, six)
    ranked = sorted(((sp, v) for sp, v in sim["leads"].items() if v["n"] >= 8),
                    key=lambda kv: -((kv[1]["wr"] or 0) * kv[1]["n_eff"] + 4 * (sim["wr"] or .5))
                    / (kv[1]["n_eff"] + 4))
    opp = []
    for sp in six:
        dg = plan["digest"].get(sp) or {}
        ans = plan["answers_cache"].get(sp)
        opp.append({"species": sp, "usage": dg.get("usage"),
                    "items": dg.get("items", [])[:2], "abilities": dg.get("abilities", [])[:2],
                    "tera": dg.get("tera_types", [])[:2], "moves": dg.get("moves", [])[:6],
                    "speed": ans["speed"] if ans else None,
                    "answers": [a for a in (ans["answers"] if ans else []) if a["score"] > 0][:3],
                    "precomputed": ans is not None})
    sixb = {_base(s) for s in six}
    rules = [r for r in plan["rules"]["survivors"]
             if r["scope"].startswith("vs teams with ")
             and _base(r["scope"][len("vs teams with "):]) in sixb]
    rules.sort(key=lambda r: -abs(r["diff"]))
    my_speed = {a["species"]: a["my_speed"] for s in plan["answers_cache"].values()
                for a in s["answers"]}
    return {"team": plan["team"], "team_key": plan["team_key"], "six": six,
            "unmatched": missing, "similar": sim, "lead_ranking": ranked,
            "opponents": opp, "rules": rules[:8], "my_speed": my_speed,
            "data_label": plan["data"]["label"], "built_at": plan["built_at"]}


def _pct(x):
    return "–" if x is None else f"{x*100:.0f}%"


def text(res: dict) -> str:
    sim = res["similar"]
    L = [f"vs {', '.join(res['six'])}"
         + (f"   (not recognised: {', '.join(res['unmatched'])})" if res["unmatched"] else ""),
         f"your team: {', '.join(res['team'])}   [plan {res['team_key']}, {res['built_at']}]", ""]
    L.append(f"LEAD  (logged battles vs teams sharing >= {sim['k']} of these: {sim['battles']}, "
             f"team WR {_pct(sim['wr'])})")
    if res["lead_ranking"]:
        for sp, v in res["lead_ranking"]:
            L.append(f"  {sp:<18} {_pct(v['wr']):>4} [{_pct(v['lo'])}-{_pct(v['hi'])}]  "
                     f"n={v['n']} (effective {v['n_eff']})")
        L.append("  ranked by win rate shrunk toward the matchup average; overlapping "
                 "intervals = no clear best lead")
    else:
        L.append("  not enough similar battles for a lead recommendation")
    L += ["", "THEIR LIKELY SETS AND YOUR ANSWERS"]
    for o in res["opponents"]:
        it = ", ".join(f"{n} {p*100:.0f}%" for n, p in o["items"]) or "?"
        tera = ", ".join(f"{n} {p*100:.0f}%" for n, p in o["tera"]) or "?"
        mv = ", ".join(f"{n} {p*100:.0f}%" for n, p in o["moves"]) or "?"
        spe = f"spe {o['speed']}" if o["speed"] else ""
        L.append(f"  {o['species']}  {spe}   items: {it} | Tera: {tera}")
        L.append(f"      moves: {mv}")
        if o["answers"]:
            for a in o["answers"]:
                c = a["mine"]
                L.append(f"      -> {a['species']}: {a['why']}"
                         + (f"; {c['move']} {c['min']:.0f}-{c['max']:.0f}%" if c else "")
                         + f"; logged {a['ko']} KO / {a['kod']} KO'd")
        elif o["precomputed"]:
            L.append("      -> no clean answer by calcs: play around it")
        else:
            L.append("      -> no precomputed calcs (outside the top threats; "
                     "rebuild the plan with more threats)")
    sp_all = [(s, v, "you") for s, v in res["my_speed"].items()] + \
             [(o["species"], o["speed"], "them") for o in res["opponents"] if o["speed"]]
    for o in res["opponents"]:
        scarf = dict(o["items"]).get("Choice Scarf", 0)
        if o["speed"] and scarf >= 0.15:
            sp_all.append((f"{o['species']} (Scarf {scarf*100:.0f}%)", int(o["speed"] * 1.5),
                           "them"))
    L += ["", "SPEED (most common sets; Scarf included)",
          "  " + "  >  ".join(f"{s} {v}{'*' if who == 'them' else ''}"
                              for s, v, who in sorted(sp_all, key=lambda x: -x[1])),
          "  (* = theirs)"]
    if res["rules"]:
        L += ["", "RULES FROM YOUR LOGS FOR THESE THREATS (FDR-controlled)"]
        for r in res["rules"]:
            adj = " at equal material" if r.get("adjusted") else ""
            L.append(f"  {r['scope']}: {r['text']} {_pct(r['wr_a'])} (n={r['n_a']}) vs "
                     f"{r['text_b']} {_pct(r['wr_b'])} (n={r['n_b']}); "
                     f"{r['diff']*100:+.0f} pts{adj} [{r['lo']*100:+.0f}, {r['hi']*100:+.0f}], "
                     f"q={r['q']:.2f}")
    L += ["", f"data: {res['data_label']}. Offline prep from logged bot battles; not an "
              "in-battle assistant."]
    return "\n".join(L)


def plan_path_for_export(export: str) -> Path:
    """Same key as session.team_key, without importing the session machinery."""
    import hashlib
    return PLAN_DIR / f"{hashlib.sha256(normalize_export(export).encode()).hexdigest()[:12]}.json"


def normalize_export(text: str) -> str:
    """Exact copy of teams.normalize_export (a test pins them together), kept here
    so this module imports nothing network-capable."""
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").split("\n")]
    lines = [ln for ln in lines if not ln.lstrip().startswith("#")]
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in lines]
    blocks, cur = [], []
    for ln in lines:
        if ln:
            cur.append(ln)
        elif cur:
            blocks.append("\n".join(cur))
            cur = []
    if cur:
        blocks.append("\n".join(cur))
    return "\n\n".join(blocks) + "\n"


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str]) -> int:
    """Fast entry for `pokelab.py plan --vs ...` (bypasses the full CLI)."""
    import argparse
    ap = argparse.ArgumentParser(prog="pokelab plan --vs")
    ap.add_argument("--vs", required=True, help='opponent six, e.g. "Great Tusk, Gholdengo, ..."')
    ap.add_argument("--team", default=None, help="team file (default: teams.mine from config)")
    ap.add_argument("--plan", default=None, help="plan JSON (default: the team's built plan)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--config", default=None)
    a, _ = ap.parse_known_args(argv)
    if a.plan:
        path = Path(a.plan)
    else:
        if a.team:
            team_p = Path(a.team)
        else:
            from ..config import load as load_cfg
            team_p = load_cfg(a.config).path_of("teams.mine")
        path = plan_path_for_export(team_p.read_text(encoding="utf-8"))
    if not path.exists():
        print(f"no game plan built for this team yet ({path.name}).\n"
              "Build it first:  python pokelab.py plan" + (f" --team {a.team}" if a.team else ""))
        return 2
    res = lookup(load(path), a.vs)
    print(json.dumps(res, indent=1) if a.json else text(res))
    return 0
