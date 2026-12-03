"""Replay review: where a finished game of mine diverged from the plan, and the
turns where the strongest local engine disagreed most.

    pokelab review <replay URL | replay .json | server log .json | .log> [--player NAME]

Only FINISHED games are accepted (the log must contain |win| or |tie|), and URLs
only from replay.pokemonshowdown.com. Live battles are refused: this is an
after-the-game study tool, never in-battle assistance (master prompt §4.4, §5).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .features import extract
from . import vs as vsmod

REPLAY_HOSTS = ("replay.pokemonshowdown.com",)


class ReviewError(RuntimeError):
    pass


# ------------------------------------------------------------------ loading
def fetch(source: str) -> dict:
    """Replay dict {id, formatid, players, log (str), uploadtime} from a URL or file."""
    if re.match(r"https?://", source):
        from urllib.parse import urlparse
        u = urlparse(source)
        if u.hostname not in REPLAY_HOSTS:
            raise ReviewError(
                f"only finished replays from {', '.join(REPLAY_HOSTS)} can be reviewed "
                f"(got {u.hostname}). Live battles are never analysed.")
        url = source.split("?")[0].rstrip("/")
        url = re.sub(r"\.(json|log)$", "", url) + ".json"
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": "PokeLab replay review"})
        with urllib.request.urlopen(req, timeout=30) as r:          # noqa: S310
            d = json.loads(r.read().decode("utf-8"))
        return normalise(d)
    p = Path(source)
    if not p.exists():
        raise ReviewError(f"no such file: {source}")
    txt = p.read_text(encoding="utf-8", errors="replace")
    if p.suffix == ".json":
        return normalise(json.loads(txt))
    if p.suffix in (".html", ".htm"):
        m = re.search(r'<script type="text/plain" class="battle-log-data">(.*?)</script>',
                      txt, re.S)
        if not m:
            raise ReviewError("no battle log found in that HTML file")
        txt = m.group(1)
    return normalise({"log": txt, "id": p.stem})


def normalise(d: dict) -> dict:
    """Accept Showdown replay JSON, a local server log JSON, or a bare log."""
    log = d.get("log")
    if isinstance(log, list):
        log = "\n".join(log)
    log = log or ""
    players = d.get("players") or [d.get("p1"), d.get("p2")]
    if not all(players):
        found = dict(re.findall(r"^\|player\|(p[12])\|([^|]+)\|", log, re.M))
        players = [found.get("p1", "p1"), found.get("p2", "p2")]
    fmt = d.get("formatid") or d.get("format") or ""
    if not fmt or " " in fmt:
        m = re.search(r"^\|tier\|(.+)$", log, re.M)
        fmt = re.sub(r"[^a-z0-9]", "", (m.group(1) if m else fmt).lower())
    if not re.search(r"^\|(win|tie)\b", log, re.M):
        raise ReviewError("this log has no |win| or |tie| line: only finished games can be "
                          "reviewed (live battles are never analysed)")
    up = d.get("uploadtime")
    if not up and d.get("timestamp"):
        try:
            from datetime import datetime
            up = int(datetime.strptime(d["timestamp"][:24], "%a %b %d %Y %H:%M:%S")
                     .timestamp())
        except ValueError:
            up = None
    return {"id": str(d.get("id") or d.get("roomid") or "replay"), "formatid": fmt,
            "players": [str(x) for x in players], "log": log, "uploadtime": up}


def _side(rep: dict, plan: dict, player: str | None) -> str:
    ids = [vsmod._id(p) for p in rep["players"]]
    if player:
        pid = vsmod._id(player)
        if pid in ids:
            return f"p{ids.index(pid) + 1}"
        raise ReviewError(f"{player!r} did not play in this game ({', '.join(rep['players'])})")
    team = {vsmod._base(s) for s in plan["team"]}
    score = {}
    for side in ("p1", "p2"):
        sp = re.findall(rf"^\|poke\|{side}\|([^,|]+)", rep["log"], re.M)
        score[side] = len(team & {vsmod._base(s) for s in sp})
    if max(score.values()) < 3:
        raise ReviewError("neither side's team matches the plan's team; pass --player NAME "
                          "or --team FILE")
    return max(score, key=score.get)


# ------------------------------------------------------------------ plan divergence
def _relevant(r: dict, opp: set[str]) -> bool:
    if r["scope"] == "all battles":
        return True
    if r["scope"].startswith("vs teams with "):
        return vsmod._base(r["scope"][len("vs teams with "):]) in opp
    return False


def divergence(plan: dict, f: dict) -> list[dict]:
    opp = {vsmod._base(s) for s in f["opp_team"]}
    rules = [r for r in plan["rules"]["survivors"] if _relevant(r, opp)]
    notes = []
    # lead
    res = vsmod.lookup(plan, ", ".join(f["opp_team"]))
    if res["lead_ranking"]:
        best, v = res["lead_ranking"][0]
        mine = res["similar"]["leads"].get(f["my_lead"] or "")
        if f["my_lead"] != best:
            overl = mine and mine["wr"] is not None and mine["hi"] >= v["lo"]
            notes.append({"kind": "lead", "severity": "low" if overl else "high",
                          "text": f"You led {f['my_lead']}; vs similar teams the plan's best "
                                  f"lead is {best} ({vsmod._pct(v['wr'])}, n={v['n']}) vs "
                                  f"{f['my_lead']} "
                                  + (f"{vsmod._pct(mine['wr'])} (n={mine['n']})" if mine
                                     and mine["wr"] is not None else "(no data)")
                                  + (" – intervals overlap, so this is a small deviation"
                                     if overl else "")})
        else:
            notes.append({"kind": "lead", "severity": "ok",
                          "text": f"Lead {best} matches the plan."})
    # tera
    t = f["my_tera"]
    for r in rules:
        if r["family"] != "tera":
            continue
        txt = r["text"]
        hit = ((txt.startswith("Tera on ") and t and t["species"] == txt[8:])
               or (txt == "Tera by turn 5" and t and t["turn"] <= 5)
               or (txt == "no Tera at all" and not t))
        if hit and r["diff"] < 0:
            notes.append({"kind": "tera", "severity": "high",
                          "text": f"{txt}"
                                  + (f" (turn {t['turn']})" if t else "")
                                  + f": the logs say {r['diff']*100:+.0f} pts "
                                    f"[{r['lo']*100:+.0f}, {r['hi']*100:+.0f}] ({r['scope']}, "
                                    f"n={r['n_a']}/{r['n_b']}, q={r['q']:.2f})"})
        elif not hit and r["diff"] > 0 and txt.startswith("Tera on "):
            notes.append({"kind": "tera", "severity": "low",
                          "text": f"Plan: {txt} did better ({r['diff']*100:+.0f} pts, "
                                  f"{r['scope']}); you "
                                  + (f"used Tera on {t['species']}" if t else "did not Tera")})
    # preserve / trade
    for r in rules:
        if r["family"] != "alive" or r["diff"] <= 0:
            continue
        sp = r["subjects"][0]
        turn = int(r["text"].rsplit(" ", 1)[-1])
        ft = f["my_faint"].get(sp)
        if f["turns"] >= turn and ft is not None and ft < turn:
            notes.append({"kind": "preserve", "severity": "high",
                          "text": f"Lost {sp} on turn {ft}; plan: keep it until turn {turn} "
                                  f"({r['scope']}: {r['diff']*100:+.0f} pts at equal material, "
                                  f"q={r['q']:.2f})"})
    # first to faint
    if f["my_faint"]:
        first = min(f["my_faint"], key=f["my_faint"].get)
        for r in rules:
            if r["family"] == "first" and r["diff"] < 0 and r["subjects"][:1] == [first]:
                notes.append({"kind": "first", "severity": "high",
                              "text": f"{first} fell first (turn {f['my_faint'][first]}); "
                                      f"{r['scope']}: {r['diff']*100:+.0f} pts when that "
                                      f"happens (q={r['q']:.2f})"})
    seen, out = set(), []
    for n in notes:
        if n["text"] not in seen:
            seen.add(n["text"])
            out.append(n)
    return out


# ------------------------------------------------------------------ engine pass
def engine_pass(cfg, rep: dict, side: str, agent: str = "Kakuna", log=print,
                timeout: int = 1800) -> dict:
    from ..engines import SHIMS, venv_python
    py = venv_python(cfg.get("engines.metamon.python"))
    if not py or not Path(py).exists():
        raise ReviewError("Metamon is not installed, so the engine pass is unavailable "
                          "(bash setup/setup.sh --engines core,metamon). Plan checks still ran.")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump(rep, fh)
        path = fh.name
    env = dict(os.environ)
    env["METAMON_CACHE_DIR"] = str(cfg.path_of("engines.metamon.cache_dir"))
    env["PYTHONHASHSEED"] = "0"      # set iteration order in the parser -> reproducible
    if not cfg.get("engines.metamon.attention_shim", True):
        env["POKELAB_ATTENTION_SHIM"] = "0"
    log(f"[review] engine pass with metamon:{agent} (loads the model; ~1-2 min on CPU)")
    try:
        r = subprocess.run([py, str(SHIMS / "metamon_review.py"), path, side, agent],
                           capture_output=True, text=True, timeout=timeout,
                           cwd=str(cfg.path_of("engines.metamon.root")), env=env)
    finally:
        os.unlink(path)
    last = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
    if r.returncode != 0 or not last:
        tail = "\n".join(r.stderr.strip().splitlines()[-4:])
        raise ReviewError(f"engine pass failed (Metamon's replay parser rejects some games, "
                          f"e.g. with Zoroark or unusual messages):\n{tail}")
    return json.loads(last[-1])


def worst_turns(eng: dict, k: int = 5) -> list[dict]:
    d = [x for x in eng["decisions"] if x["played"] != x["engine"]]
    if any(x.get("advantage") is not None for x in d):
        d.sort(key=lambda x: (x["advantage"] if x["advantage"] is not None else 0))
    else:
        d.sort(key=lambda x: x["p_played"])
    return d[:k]


# ------------------------------------------------------------------ report
def review(cfg, source: str, plan: dict, player: str | None = None, engine: bool = True,
           log=print) -> dict:
    rep = fetch(source)
    side = _side(rep, plan, player)
    lines = rep["log"].split("\n")
    p1 = re.findall(r"^\|poke\|p1\|([^,|]+)", rep["log"], re.M)
    p2 = re.findall(r"^\|poke\|p2\|([^,|]+)", rep["log"], re.M)
    win = re.search(r"^\|win\|(.+)$", rep["log"], re.M)
    win_side = None
    if win:
        wid = vsmod._id(win.group(1))
        win_side = "p1" if wid == vsmod._id(rep["players"][0]) else "p2"
    f = extract(lines, side, [s.replace("-*", "") for s in p1],
                [s.replace("-*", "") for s in p2], win_side)
    out = {"replay": rep["id"], "format": rep["formatid"], "side": side,
           "me": rep["players"][0 if side == "p1" else 1],
           "opponent": rep["players"][1 if side == "p1" else 0], "features": f,
           "divergence": divergence(plan, f), "engine": None, "engine_error": None}
    if engine:
        try:
            agent = "Kakuna"
            ceil = str((cfg.get("evaluation") or {}).get("ceiling") or "")
            if ceil.startswith("metamon:"):
                agent = ceil.split(":", 1)[1].split("@")[0]
            out["engine"] = engine_pass(cfg, rep, side, agent, log=log)
        except ReviewError as e:
            out["engine_error"] = str(e)
    return out


def markdown(res: dict, plan: dict) -> str:
    f = res["features"]
    res_txt = {1: "won", 0: "lost", None: "tie"}[f["won"]]
    L = [f"# Replay review: {res['replay']}", "",
         f"{res['me']} ({res['side']}) vs {res['opponent']} | {res['format']} | {res_txt} in "
         f"{f['turns']} turns", "",
         f"Your team: {', '.join(f['my_team'])}  ",
         f"Their team: {', '.join(f['opp_team'])}  ",
         f"Leads: {f['my_lead']} vs {f['opp_lead']}"
         + (f" | your Tera: {f['my_tera']['species']} ({f['my_tera']['type']}) on turn "
            f"{f['my_tera']['turn']}" if f["my_tera"] else " | you did not Tera"), "",
         "## Where the game left the plan", ""]
    icon = {"high": "**✗**", "low": "~", "ok": "✓"}
    if res["divergence"]:
        L += [f"- {icon[n['severity']]} {n['text']}" for n in res["divergence"]]
    else:
        L.append("- Nothing in this game contradicts a rule in the plan.")
    L += ["", f"Plan rules come from {plan['data']['battles']} logged battles "
              f"({plan['data']['label']}); each is FDR-controlled and shown with its n.", "",
          "## Turns where the engine disagreed most", ""]
    eng = res["engine"]
    if eng:
        d = eng["decisions"]
        agree = sum(x["played"] == x["engine"] for x in d) / max(len(d), 1)
        L += [f"metamon:{eng['agent']} (checkpoint {eng['checkpoint']}) read the game from your "
              f"side: it would have made your move in **{agree*100:.0f}%** of {len(d)} "
              "decisions. Turns ranked by the critic's advantage of your move "
              "(Q(s, your move) − V(s); more negative = worse in its estimate):", "",
              "| turn | you | vs | you played (engine prob.) | engine wanted (prob.) | advantage |",
              "|---:|---|---|---|---|---:|"]
        for x in worst_turns(eng):
            adv = f"{x['advantage']:.1f}" if x.get("advantage") is not None else "–"
            tl = f"{x['turn']} (replacement)" if x.get("forced_switch") else f"{x['turn']}"
            L.append(f"| {tl} | {x['active']} | {x['opponent']} | {x['played']} "
                     f"({x['p_played']*100:.0f}%) | {x['engine']} ({x['p_engine']*100:.0f}%) | "
                     f"{adv} |")
        L += ["", "The engine reconstructs hidden information (sets, items) with Metamon's "
                  "team predictor, so a disagreement can come from a wrong guess about the "
                  "opponent's set. Treat these as turns to look at again, not verdicts."]
    else:
        L.append(f"- Engine pass unavailable: {res['engine_error'] or 'skipped (--no-engine)'}")
    return "\n".join(L)
