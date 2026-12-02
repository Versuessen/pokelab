"""Turn a completed run into a Markdown + HTML report with CIs and recommendations."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from . import db, teams as teamlib
from .stats import benjamini_hochberg, required_n, two_proportion_p, wilson

CSS = """
:root{--bg:#0f1115;--fg:#e6e6e6;--mut:#9aa0aa;--acc:#7aa2f7;--good:#9ece6a;--bad:#f7768e;--warn:#e0af68}
*{box-sizing:border-box}body{background:var(--bg);color:var(--fg);font:15px/1.6 -apple-system,Segoe UI,Roboto,sans-serif;max-width:64rem;margin:0 auto;padding:2rem}
h1,h2,h3{line-height:1.25}h1{border-bottom:2px solid var(--acc);padding-bottom:.4rem}
h2{margin-top:2rem;color:var(--acc)}table{border-collapse:collapse;width:100%;margin:1rem 0;font-size:14px}
th,td{border:1px solid #262b36;padding:.4rem .6rem;text-align:left}th{background:#171a21}
tr:nth-child(even){background:#13161c}code{background:#171a21;padding:.1rem .35rem;border-radius:3px}
.good{color:var(--good)}.bad{color:var(--bad)}.warn{color:var(--warn)}.mut{color:var(--mut)}
.bar{display:inline-block;height:9px;background:var(--acc);border-radius:5px;vertical-align:middle}
blockquote{border-left:3px solid var(--warn);margin:1rem 0;padding:.5rem 1rem;background:#171a21;color:var(--mut)}
"""


def _fetch(con: sqlite3.Connection, run_id: str):
    b = con.execute(
        "SELECT * FROM battles WHERE run_id=? AND won IS NOT NULL", (run_id,)).fetchall()
    mu = {r["matchup_id"]: dict(r) for r in con.execute(
        "SELECT * FROM matchups WHERE run_id=?", (run_id,)).fetchall()}
    mons = con.execute(
        "SELECT mb.* FROM mon_battle mb JOIN battles bb USING(battle_id) "
        "WHERE bb.run_id=?", (run_id,)).fetchall()
    meta = con.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    return [dict(r) for r in b], mu, [dict(r) for r in mons], dict(meta) if meta else {}


def matchup_rows(battles, matchups):
    agg: dict[str, dict] = {}
    for r in battles:
        a = agg.setdefault(r["matchup_id"], {"n": 0, "wins": 0, "turns": 0})
        a["n"] += 1
        a["wins"] += r["won"] or 0
        a["turns"] += r["turns"] or 0
    out = []
    for mid, a in agg.items():
        lo, hi = wilson(a["wins"], a["n"])
        out.append({
            "matchup": mid, "n": a["n"], "wins": a["wins"],
            "wr": a["wins"] / a["n"], "lo": lo, "hi": hi,
            "turns": a["turns"] / a["n"] if a["n"] else 0,
            "holdout": bool(matchups.get(mid, {}).get("is_holdout")),
            "weight": matchups.get(mid, {}).get("weight"),
            "archetype": matchups.get(mid, {}).get("archetype") or "",
        })
    return sorted(out, key=lambda r: r["wr"])


def contribution_rows(mons):
    me = [m for m in mons if m["side"] == "me"]
    agg: dict[str, dict] = {}
    for m in me:
        a = agg.setdefault(m["species"], {
            "n": 0, "dealt": 0.0, "taken": 0.0, "kos": 0, "faints": 0, "hp": 0.0})
        a["n"] += 1
        a["dealt"] += m["dmg_dealt_pct"] or 0
        a["taken"] += m["dmg_taken_pct"] or 0
        a["kos"] += m["kos"] or 0
        a["faints"] += m["fainted"] or 0
        a["hp"] += m["hp_left_pct"] or 0
    rows = []
    for sp, a in agg.items():
        n = max(a["n"], 1)
        rows.append({"species": sp, "n": a["n"], "dealt": a["dealt"] / n,
                     "taken": a["taken"] / n, "kos": a["kos"] / n,
                     "faint_rate": a["faints"] / n, "hp_left": a["hp"] / n})
    if rows:
        md = max(r["dealt"] for r in rows) or 1
        mk = max(r["kos"] for r in rows) or 1
        mt = max(r["taken"] for r in rows) or 1
        for r in rows:
            r["score"] = round(0.50 * r["dealt"] / md + 0.30 * r["kos"] / mk
                               + 0.20 * r["hp_left"] / 100 - 0.20 * r["taken"] / mt, 3)
    return sorted(rows, key=lambda r: -r.get("score", 0))


def killer_rows(mons, limit: int = 20):
    counts: dict[tuple, int] = {}
    for m in mons:
        if m["side"] == "me" and m["fainted"]:
            key = (m["species"], m["fainted_to_species"] or "?", m["fainted_to_move"] or "?")
            counts[key] = counts.get(key, 0) + 1
    return sorted(({"mon": k[0], "killer": k[1], "move": k[2], "deaths": v}
                   for k, v in counts.items()), key=lambda r: -r["deaths"])[:limit]


def recommendations(mrows, crows, krows, target: float = 0.55):
    recs = []
    train = [r for r in mrows if not r["holdout"]]
    pvals = [two_proportion_p(r["wins"], r["n"], int(target * r["n"]), r["n"])
             for r in train]
    survives = benjamini_hochberg(pvals) if pvals else []

    for i, r in enumerate(train):
        sig = survives[i] if i < len(survives) else False
        if r["hi"] < target:
            causes = [k for k in krows][:3]
            recs.append({
                "kind": "CHANGE", "priority": round((target - r["wr"]) * r["n"] ** 0.5, 2),
                "what": f"Losing matchup: {r['matchup']}",
                "evidence": f"{r['wr']*100:.1f}% [{r['lo']*100:.1f}–{r['hi']*100:.1f}] "
                            f"n={r['n']}; upper bound below {target*100:.0f}% target"
                            + ("" if sig else " (not FDR-significant — treat as weak)"),
                "cause": "; ".join(f"{c['mon']} dies to {c['killer']} {c['move']} "
                                   f"({c['deaths']}x)" for c in causes),
            })
        elif r["lo"] > target:
            recs.append({"kind": "KEEP", "priority": 0.0,
                         "what": f"Winning matchup: {r['matchup']}",
                         "evidence": f"{r['wr']*100:.1f}% "
                                     f"[{r['lo']*100:.1f}–{r['hi']*100:.1f}] n={r['n']}",
                         "cause": ""})
        else:
            need = required_n(max(abs(r["wr"] - target), 0.03))
            recs.append({"kind": "TEST-NEXT", "priority": 0.5,
                         "what": f"Undetermined: {r['matchup']}",
                         "evidence": f"{r['wr']*100:.1f}% "
                                     f"[{r['lo']*100:.1f}–{r['hi']*100:.1f}] n={r['n']}",
                         "cause": f"CI straddles {target*100:.0f}%. "
                                  f"~{need} battles needed to resolve."})

    for c in crows[-2:]:
        recs.append({"kind": "TEST-NEXT", "priority": 1.0,
                     "what": f"Ablate {c['species']}",
                     "evidence": f"lowest contribution {c.get('score', 0)}; "
                                 f"faint rate {c['faint_rate']*100:.0f}%, "
                                 f"avg damage dealt {c['dealt']:.0f}%",
                     "cause": "Association only — run a paired ablation before replacing."})
    return sorted(recs, key=lambda r: -r["priority"])


def build(cfg, run_id: str | None = None, log=print) -> tuple[Path, Path]:
    con = db.connect(cfg.path_of("storage.db"))
    run_id = run_id or cfg.run_id
    battles, matchups, mons, meta = _fetch(con, run_id)
    if not battles:
        raise RuntimeError(f"no completed battles for run {run_id}")

    mrows = matchup_rows(battles, matchups)
    crows = contribution_rows(mons)
    krows = killer_rows(mons)
    recs = recommendations(mrows, crows, krows,
                           float(cfg.get("optimize.target_wr", 0.55)))

    n_total = sum(r["n"] for r in mrows)
    wins = sum(r["wins"] for r in mrows)
    lo, hi = wilson(wins, n_total)
    fmt = meta.get("battle_format", cfg["battle_format"])
    warn = teamlib.mechanic_warning(fmt, cfg, [meta.get("my_engine") or cfg.get("engines.my_seat"),
                                               meta.get("opp_engine") or cfg.get("engines.opp_seat")])

    L = [f"# Run report: `{run_id}`", ""]
    L.append(f"*{datetime.now():%Y-%m-%d %H:%M} · {n_total} battles · format `{fmt}` · "
             f"seats {meta.get('my_engine','?')} vs {meta.get('opp_engine','?')} · "
             f"team `{meta.get('my_team_id','?')}` · git `{meta.get('git_sha','?')}`*")
    L.append("")
    if warn:
        L.append(f"> **Engine capability warning ({fmt}):** {warn}\n")
    L += ["## Overall", ""]
    if any(r.get("weight") is not None for r in mrows):
        from .field import weighted_win_rate
        ww = weighted_win_rate([{"weight": r["weight"] or 0, "wins": r["wins"], "n": r["n"]}
                                for r in mrows])
        if ww:
            L.append(f"- **Field-weighted win rate: {ww[0]*100:.1f}% [{ww[1]*100:.1f}–"
                     f"{ww[2]*100:.1f}]** (field `{meta.get('field_id') or '?'}`; weights = "
                     "modelled archetype share / teams per archetype; 95% normal-approx CI)")
        by_a: dict = {}
        for r in mrows:
            a = by_a.setdefault(r["archetype"] or "?", {"wins": 0, "n": 0, "w": 0.0})
            a["wins"] += r["wins"]; a["n"] += r["n"]; a["w"] += r["weight"] or 0
    L += [f"- Unweighted win rate: **{wins/n_total*100:.1f}%** "
          f"[{lo*100:.1f}–{hi*100:.1f}] ({wins}/{n_total})",
          f"- Mean turns: {sum(r['turns']*r['n'] for r in mrows)/max(n_total,1):.1f}",
          f"- Matchups: {len([r for r in mrows if not r['holdout']])} train, "
          f"{len([r for r in mrows if r['holdout']])} hold-out", ""]

    if any(r.get("weight") is not None for r in mrows):
        L += ["## By archetype", "", "| archetype | field weight | n | win rate | 95% CI |",
              "|---|---:|---:|---:|---|"]
        for a, v in sorted(by_a.items(), key=lambda kv: -kv[1]["w"]):
            alo, ahi = wilson(v["wins"], v["n"])
            L.append(f"| {a} | {v['w']*100:.1f}% | {v['n']} | {v['wins']/v['n']*100:.1f}% | "
                     f"[{alo*100:.1f}–{ahi*100:.1f}] |")
        L.append("")
    L += ["## Win rate by matchup (95% Wilson CI)", "",
          "| matchup | n | win rate | 95% CI | turns | set |",
          "|---|---:|---:|---|---:|---|"]
    for r in mrows:
        L.append(f"| {r['matchup']} | {r['n']} | {r['wr']*100:.1f}% | "
                 f"[{r['lo']*100:.1f}–{r['hi']*100:.1f}] | {r['turns']:.0f} | "
                 f"{'HOLD-OUT' if r['holdout'] else 'train'} |")

    if crows:
        L += ["", "## Per-Pokemon contribution", "",
              "| mon | games | dmg dealt % | dmg taken % | KOs | faint rate | HP left | score |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for c in crows:
            L.append(f"| {c['species']} | {c['n']} | {c['dealt']:.0f} | {c['taken']:.0f} | "
                     f"{c['kos']:.2f} | {c['faint_rate']*100:.0f}% | "
                     f"{c['hp_left']:.0f} | {c.get('score',0)} |")

    if krows:
        L += ["", "## What is killing you", "",
              "| your mon | killed by | move | deaths |", "|---|---|---|---:|"]
        for k in krows:
            L.append(f"| {k['mon']} | {k['killer']} | {k['move']} | {k['deaths']} |")

    L += ["", "## Recommendations", ""]
    for kind in ("CHANGE", "TEST-NEXT", "KEEP"):
        sel = [r for r in recs if r["kind"] == kind]
        if not sel:
            continue
        L.append(f"### {kind}")
        for i, r in enumerate(sel, 1):
            L.append(f"{i}. **{r['what']}** — {r['evidence']}"
                     + (f"  \n   *cause:* {r['cause']}" if r["cause"] else ""))
        L.append("")

    L += ["---", "",
          "> Win rates are relative to these bots on this gauntlet — not ladder "
          "predictions. Use them to compare team versions. Contribution scores are "
          "associational; only paired ablation is causal."]

    md = "\n".join(L)
    outdir = cfg.path_of("storage.reports")
    outdir.mkdir(parents=True, exist_ok=True)
    md_path = outdir / f"{run_id}.md"
    md_path.write_text(md, encoding="utf-8")
    html_path = outdir / f"{run_id}.html"
    html_path.write_text(_html(md, run_id), encoding="utf-8")
    log(f"report written: {md_path.name}")
    return md_path, html_path


def _html(md: str, title: str) -> str:
    """Minimal markdown -> HTML (tables, headings, bold, code, lists, quotes)."""
    import html as _h
    import re
    out, in_table, in_list = [], False, False
    for line in md.split("\n"):
        esc = _h.escape(line)
        esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
        esc = re.sub(r"\*(.+?)\*", r"<em>\1</em>", esc)
        esc = re.sub(r"`(.+?)`", r"<code>\1</code>", esc)
        s = esc.strip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            if not in_table:
                out.append("<table>")
                in_table = True
                out.append("<tr>" + "".join(f"<th>{c}</th>" for c in cells) + "</tr>")
            else:
                out.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        if re.match(r"^\d+\.\s", s):
            if not in_list:
                out.append("<ol>")
                in_list = True
            out.append(f"<li>{re.sub(r'^[0-9]+[.]\s*', '', s)}</li>")
            continue
        if in_list:
            out.append("</ol>")
            in_list = False
        if s.startswith("### "):
            out.append(f"<h3>{s[4:]}</h3>")
        elif s.startswith("## "):
            out.append(f"<h2>{s[3:]}</h2>")
        elif s.startswith("# "):
            out.append(f"<h1>{s[2:]}</h1>")
        elif s.startswith("&gt; "):
            out.append(f"<blockquote>{s[5:]}</blockquote>")
        elif s.startswith("- "):
            out.append(f"<p>&bull; {s[2:]}</p>")
        elif s == "---":
            out.append("<hr>")
        elif s:
            out.append(f"<p>{s}</p>")
    if in_table:
        out.append("</table>")
    if in_list:
        out.append("</ol>")
    return (f"<!doctype html><meta charset='utf-8'><title>{_h.escape(title)}</title>"
            f"<style>{CSS}</style>" + "\n".join(out))
