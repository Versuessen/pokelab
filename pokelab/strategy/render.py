"""Render a game plan: Markdown, HTML (same style as the other reports) and a
printable one-page cheat sheet."""
from __future__ import annotations

import html
from pathlib import Path

FAMILY_TITLE = {
    "lead": "Leads",
    "tera": "Terastallization",
    "alive": "Who to preserve (compared at equal material)",
    "first": "Who must not fall first",
}
FAMILY_ORDER = ("lead", "tera", "alive", "first")
PER_FAMILY = 8


def _p(x) -> str:
    return "–" if x is None else f"{x*100:.0f}%"


def _ci(lo, hi) -> str:
    return f"[{lo*100:.0f}–{hi*100:.0f}%]"


def _calc_short(c) -> str:
    if not c:
        return "–"
    return f"{c['move']} {c['min']:.0f}–{c['max']:.0f}%"


def top_rules(plan: dict, family: str, k: int = PER_FAMILY) -> list[dict]:
    rs = [r for r in plan["rules"]["survivors"] if r["family"] == family]
    # one rule per (scope, subject): the strongest
    best = {}
    for r in sorted(rs, key=lambda r: -abs(r["diff"])):
        key = (r["scope"], tuple(r["subjects"][:1]), r["text"].split(" alive at")[0])
        best.setdefault(key, r)
    return sorted(best.values(), key=lambda r: -abs(r["diff"]))[:k]


def rule_line(r: dict) -> str:
    adj = f" ({r['adjusted']})" if r.get("adjusted") else ""
    return (f"**{r['scope']}** – {r['text']}: {_p(r['wr_a'])} (n={r['n_a']}) vs "
            f"{r['text_b']}: {_p(r['wr_b'])} (n={r['n_b']}); "
            f"**{r['diff']*100:+.1f} pts**{adj} [{r['lo']*100:+.1f}, {r['hi']*100:+.1f}], "
            f"q={r['q']:.3f}")


def _best_alive(plan: dict, scope: str, sign: int) -> list[dict]:
    """Strongest surviving equal-material alive rule per mon in a scope."""
    best = {}
    for r in plan["rules"]["survivors"]:
        if r["family"] != "alive" or r["scope"] != scope or r["diff"] * sign <= 0:
            continue
        sp = r["subjects"][0]
        if sp not in best or abs(r["diff"]) > abs(best[sp]["diff"]):
            best[sp] = r
    return sorted(best.values(), key=lambda r: -abs(r["diff"]))


def _preserve_lines(plan: dict) -> list[str]:
    keep = _best_alive(plan, "all battles", +1)
    trade = _best_alive(plan, "all battles", -1)
    fmt = lambda r: (f"{r['subjects'][0]} (alive at turn {r['text'].rsplit(' ', 1)[-1]}: "
                     f"{r['diff']*100:+.0f} pts [{r['lo']*100:+.0f}, {r['hi']*100:+.0f}] at "
                     f"equal material, n={r['n_a']}+{r['n_b']}, q={r['q']:.3f})")
    L = []
    if keep:
        L += ["", "**Preserve:** " + "; ".join(fmt(r) for r in keep)]
    if trade:
        L += ["", "**Fine to trade early:** " + "; ".join(fmt(r) for r in trade),
              "", "*Battles where these were still alive went worse than battles with the same "
              "number of mons left where they had already gone: they do their job early "
              "(pivoting, absorbing a hit), so don't over-preserve them.*"]
    if not keep and not trade:
        L += ["", "*Across all battles no single mon's survival matters more than another's at "
              "equal material; see the matchup-specific rules below.*"]
    return L


def markdown(plan: dict) -> str:
    d, idn = plan["data"], plan["identity"]
    L = [f"# Game plan: {', '.join(plan['team'])}", "",
         f"Team `{plan['team_key']}` | {plan['format']} | built {plan['built_at']} from "
         f"**{d['battles']} logged battles** ({d['label']}) | overall {_p(d['wins']/d['battles'])} | "
         f"usage {d['usage']}", "",
         "> Every number below comes from logged battles against local bots, with its n. "
         "Rules are associations, filtered for false discoveries; they describe how this "
         "team's battles went, not guaranteed causes. This is a study aid for offline prep.",
         "", "## Identity", "",
         f"- **Archetype:** {idn['archetype']}",
         f"- **Win conditions:** {', '.join(idn['win_conditions'])} (largest share of KOs in wins)",
         "", "| mon | item | Tera | roles | KOs / battle | share of KOs in wins |",
         "|---|---|---|---|---:|---:|"]
    for m in idn["mons"]:
        L.append(f"| {m['species']} | {m['item'] or '–'} | {m['tera'] or '–'} | "
                 f"{', '.join(m['roles']) or '–'} | {m['kos_per_battle']} | "
                 f"{m['ko_share_in_wins']*100:.0f}% |")
    L += _preserve_lines(plan)
    L += ["", "## Team preview", "",
          "Lead = the lead with the highest win rate in that matchup, shrunk toward the "
          "matchup average (needs ≥ 3 leads with ≥ 10 battles each). Picking the best of six "
          "flatters it, so **better?** says whether that lead beats the other leads after "
          "false-discovery control (✓ = yes, with the difference; blank = not shown to be "
          f"better, any lead is fine). Leads were {d['lead_assignment']}. In singles all six "
          "come, so the back line is everything else; *keep healthy* is the mon whose survival "
          "matters most there (equal-material rule).", "",
          "| matchup | battles | team WR | lead | lead WR [95% CI] (n) | better? | keep healthy |",
          "|---|---:|---:|---|---|---|---|"]
    for r in plan["preview"]:
        if not r["battles"]:
            continue
        if r["lead"]:
            s = r["lead_stats"][r["lead"]]
            lead = f"{_p(s['wr'])} {_ci(s['lo'], s['hi'])} (n={s['n']})"
        else:
            lead = "too few battles"
        k = r["keep"]
        keep_s = (f"{k['species']} to turn {k['turn']} ({k['diff']*100:+.0f} pts, q={k['q']:.2f})"
                  if k else "–")
        sig = (f"✓ {r['lead_rule']['diff']*100:+.0f} pts (q={r['lead_rule']['q']:.2f})"
               if r.get("lead_significant") else "")
        L.append(f"| {r['scope']} | {r['battles']} | {_p(r['wr'])} | {r['lead'] or '–'} | "
                 f"{lead} | {sig} | {keep_s} |")

    L += ["", "## Threat cheat sheet", "",
          "Answers in priority order from damage calcs (@smogon/calc, the threat's most common "
          "set) and speed; *logged* = how often that mon KO'd the threat / was KO'd by it in "
          "these battles.", ""]
    for s in plan["sheet"]:
        st = s["set"]
        L += [f"### {s['threat']}",
              f"Likely: {st.get('item') or '?'}, {st.get('ability') or '?'}, Tera "
              f"{st.get('teraType') or '?'}; {', '.join(st.get('moves') or [])}; "
              f"speed {s['speed']}", "",
              "| answer | why | you hit | it hits you | speed | logged KO / KO'd |",
              "|---|---|---|---|---:|---:|"]
        for a in s["answers"][:4]:
            L.append(f"| {a['species']} | {a['why']} | {_calc_short(a['mine'])} | "
                     f"{_calc_short(a['theirs'])} | {a['my_speed']} | {a['ko']} / {a['kod']} |")
        best = s["answers"][0] if s["answers"] else None
        if best and best["mine"] and best["mine"].get("desc"):
            L.append(f"\n<small>{best['mine']['desc']}</small>")
        if best and best["theirs"] and best["theirs"].get("desc"):
            L.append(f"<small>{best['theirs']['desc']}</small>")
        L.append("")

    rr = plan["rules"]
    L += ["## Decision rules mined from the logs", "",
          f"{rr['summary']}. Each rule shows both arms with n, the difference with its 95% CI, "
          "and the Benjamini–Hochberg q-value. Only survivors appear. 'Alive' rules compare "
          "battles with the same number of mons left on each side at that turn "
          "(Mantel–Haenszel), so they measure which mon is missing, not who is ahead.", ""]
    for fam in FAMILY_ORDER:
        rs = top_rules(plan, fam)
        if not rs:
            continue
        n_all = sum(1 for r in rr["survivors"] if r["family"] == fam)
        L += [f"### {FAMILY_TITLE[fam]}", ""]
        L += [f"- {rule_line(r)}" for r in rs]
        if n_all > len(rs):
            L.append(f"- … {n_all - len(rs)} more in the full list (plan JSON / HTML appendix)")
        L.append("")
    L += ["## How to read this", "",
          "- **n** is battles. Intervals are 95%: Wilson for single win rates, Newcombe for "
          "raw differences, Mantel–Haenszel (Sato variance) for equal-material differences "
          "(equal material = same number of mons left on each side).",
          "- **q** is the false-discovery-adjusted p-value over every rule tested for this "
          f"team ({rr['tested']} tests). Rules with q > {rr['q']} are hidden.",
          f"- Data: {d['label']}. Opponent policies: "
          + ", ".join(f"{k or '?'} {v}" for k, v in sorted(d["opp_policies"].items(),
                                                           key=lambda kv: -kv[1])) + ".",
          "- `pokelab plan --vs \"six species\"` answers for one opponent team from this plan."]
    return "\n".join(L)


def appendix_html(plan: dict) -> str:
    rows = sorted(plan["rules"]["survivors"], key=lambda r: (r["family"], r["q"]))
    out = ["<details><summary>All surviving rules "
           f"({len(rows)})</summary><table><tr><th>family</th><th>scope</th><th>rule</th>"
           "<th>A</th><th>B</th><th>diff [95% CI]</th><th>q</th></tr>"]
    for r in rows:
        out.append(
            f"<tr><td>{r['family']}</td><td>{html.escape(r['scope'])}</td>"
            f"<td>{html.escape(r['text'])} vs {html.escape(r['text_b'])}"
            f"{' (' + r['adjusted'] + ')' if r.get('adjusted') else ''}</td>"
            f"<td>{_p(r['wr_a'])} n={r['n_a']}</td><td>{_p(r['wr_b'])} n={r['n_b']}</td>"
            f"<td>{r['diff']*100:+.1f} [{r['lo']*100:+.1f}, {r['hi']*100:+.1f}]</td>"
            f"<td>{r['q']:.3f}</td></tr>")
    out.append("</table></details>")
    return "\n".join(out)


def cheatsheet_html(plan: dict) -> str:
    """One printable page: leads, answers, the strongest rules."""
    e = html.escape
    d = plan["data"]
    leads = [r for r in plan["preview"] if r["lead"]][:12]
    rows_l = "".join(
        f"<tr><td>{e(r['scope'][3:])}</td><td><b>{e(r['lead'])}</b>"
        f"{' ✓' if r.get('lead_significant') else ''}</td>"
        f"<td>{_p(r['lead_stats'][r['lead']]['wr'])} n={r['lead_stats'][r['lead']]['n']}</td>"
        f"<td>{e(r['keep']['species']) if r['keep'] else ''}</td></tr>" for r in leads)
    rows_a = "".join(
        f"<tr><td>{e(s['threat'])}</td><td>{s['speed']}</td><td>"
        + "; ".join(f"<b>{e(a['species'])}</b> {e(_calc_short(a['mine']))}"
                    for a in s["answers"][:2] if a["score"] > 0)
        + "</td></tr>" for s in plan["sheet"])
    rules = []
    for fam in FAMILY_ORDER:
        for r in top_rules(plan, fam, 2):
            rules.append(f"<li><b>{e(r['scope'])}</b>: {e(r['text'])} "
                         f"{r['diff']*100:+.0f} pts [{r['lo']*100:+.0f}, {r['hi']*100:+.0f}] "
                         f"(n={r['n_a']}/{r['n_b']}, q={r['q']:.2f})</li>")
    speeds = ", ".join(f"{m['species']}" for m in plan["identity"]["mons"])
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>Cheat sheet {e(plan['team_key'])}</title>
<style>
 @page {{ size: A4; margin: 10mm; }}
 body {{ font: 9.5pt/1.25 system-ui, sans-serif; margin: 0 auto; max-width: 190mm; color:#111 }}
 h1 {{ font-size: 13pt; margin: 0 0 2mm }} h2 {{ font-size: 10.5pt; margin: 3mm 0 1mm }}
 table {{ border-collapse: collapse; width: 100% }} td, th {{ border-bottom: 1px solid #ddd;
 padding: 1px 4px; text-align: left; vertical-align: top }} th {{ background: #f3f3f3 }}
 .cols {{ display: grid; grid-template-columns: 1fr 1.4fr; gap: 4mm }}
 .small {{ color: #555; font-size: 8pt }} ul {{ margin: 0; padding-left: 4mm }}
</style></head><body>
<h1>{e(', '.join(plan['team']))}</h1>
<div class="small">{e(plan['identity']['archetype'])} · win conditions
{e(', '.join(plan['identity']['win_conditions']))} · {d['battles']} logged battles
({e(d['label'])}) · team {e(plan['team_key'])} · {e(plan['built_at'])}</div>
<div class="cols"><div>
<h2>Lead by matchup</h2><table><tr><th>vs</th><th>lead</th><th>WR</th><th>keep</th></tr>
{rows_l}</table></div><div>
<h2>Answers (calc vs most common set)</h2><table><tr><th>threat</th><th>spe</th>
<th>answers</th></tr>{rows_a}</table></div></div>
<h2>Strongest rules (FDR q ≤ {plan['rules']['q']})</h2><ul>{''.join(rules)}</ul>
<div class="small">Team: {e(speeds)}. Associations from logged bot battles, not guarantees.
Offline study aid; never used during a live battle.</div>
</body></html>"""


def write(cfg, plan: dict) -> tuple[Path, Path, Path]:
    from ..report import _html
    outdir = cfg.path_of("storage.reports")
    outdir.mkdir(parents=True, exist_ok=True)
    base = f"plan-{plan['team_key']}"
    md = markdown(plan)
    mdp, hp, cp = outdir / f"{base}.md", outdir / f"{base}.html", outdir / f"{base}-cheatsheet.html"
    mdp.write_text(md, encoding="utf-8")
    h = _html(md, base)
    h = h.replace("</body>", appendix_html(plan) + "</body>") if "</body>" in h else \
        h + appendix_html(plan)
    hp.write_text(h, encoding="utf-8")
    cp.write_text(cheatsheet_html(plan), encoding="utf-8")
    return mdp, hp, cp
