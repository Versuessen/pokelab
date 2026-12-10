"""Auto-train: the desktop app's one-button team optimisation.

Input: a format, 0-6 Pokémon (complete, partial or just species), per-slot
locks, and the opponents (the current meta by default). Everything else is
automatic:

1. Fill: missing Pokémon and missing set details are completed from how the
   format is played (Smogon usage stats; for formats too new to have them, the
   replays in the team library), else from simple rules (STAB, coverage, role
   spreads). The result is checked by Showdown's validator.
2. Climb: coordinate descent over every unlocked slot. Each slot's neighbours
   cover the species itself, moves, item, ability, nature, EV/Stat-Point
   spread, IVs and Tera type, usage-ranked options first and off-meta options
   in rotation across sweeps. Candidates are screened, and a change is only
   kept when a paired sequential test on fresh battles accepts it (the
   existing optimizer, session.OptimizeMode).
3. Routes: when a full sweep finds nothing better (a local optimum), the
   search restarts from a different team built around the locked Pokémon
   ("rebuild": keep half of the best team; "fresh": keep only locks), climbs
   again, and the route's best team must beat the overall best in a paired
   test to replace it. It stops after `routes_without_gain` routes in a row
   fail, or `max_routes`.
4. Final: the best team (and the user's own team, if it was complete) is
   measured on fresh battles against hold-out opponents the search never
   used. Only these numbers are shown as the result.

What "done" means is stated in the result: no tested change improved the team
by the test's effect size, and N alternative routes ended worse. It is the
best team found, not a proof of the best possible team.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
import re
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import session as sm
from .session import (OptimizeMode, SPRT, pair_counts, prob_greater, stable_seed,
                      weighted_estimate)

ROOT = Path(__file__).resolve().parent.parent
STATS = ("hp", "atk", "def", "spa", "spd", "spe")

PARAMS = {
    # bring N of 6 (team preview formats): tested per common opponent after the search
    "bring_opponents": 6, "bring_arms": 5, "bring_k1": 12, "bring_k2": 24, "bring_p": 0.2,
    "sweeps": 6,                  # per route; a sweep without improvement ends it earlier
    "max_species_swaps": 999,
    "swap_candidates": 4,
    "max_neighbours": 12,         # usage-ranked neighbours per slot
    "explore_neighbours": 8,      # off-meta neighbours per slot, rotating by sweep
    "max_routes": 4,
    "routes_without_gain": 2,
    "route_keep": 0.5,            # "rebuild" routes keep this share of the best team
    "final_battles_per_opp": 8,
    "objective": "mean",
}

# Status moves worth considering when no usage data says otherwise (score ~ value).
STATUS_VALUE = {
    "swordsdance": 3, "nastyplot": 3, "dragondance": 3, "quiverdance": 3, "shellsmash": 3,
    "calmmind": 2.5, "bulkup": 2.2, "coil": 2, "irondefense": 1, "agility": 1.4,
    "stealthrock": 2.6, "spikes": 2, "toxicspikes": 1.4, "stickyweb": 2,
    "toxic": 2, "willowisp": 2, "thunderwave": 1.8, "spore": 3, "sleeppowder": 2,
    "glare": 2, "yawn": 1.4, "recover": 2.5, "roost": 2.5, "slackoff": 2.5,
    "softboiled": 2.5, "moonlight": 2, "synthesis": 2, "morningsun": 2, "shoreup": 2.5,
    "strengthsap": 2.5, "wish": 2, "protect": 1.5, "substitute": 1.5, "leechseed": 1.8,
    "defog": 1.8, "partingshot": 2, "taunt": 1.8, "encore": 1.8, "trickroom": 1.5,
    "haze": 1.2, "whirlwind": 1.2, "roar": 1.2, "healingwish": 1.5, "painsplit": 1.5,
    "tailwind": 1.2, "reflect": 1.2, "lightscreen": 1.2, "auroraveil": 1.6,
}
# Doubles: support that wins games (scores comparable to a strong STAB attack ~2-3).
DOUBLES_VALUE = {
    "protect": 3.2, "detect": 3.0, "spikyshield": 3.0, "kingsshield": 3.0, "banefulbunker": 3.0,
    "silktrap": 3.0, "burningbulwark": 3.0, "fakeout": 3.0, "tailwind": 2.6, "trickroom": 2.4,
    "followme": 2.3, "ragepowder": 2.3, "helpinghand": 1.6, "wideguard": 1.6, "icywind": 2.0,
    "electroweb": 1.8, "snarl": 1.6, "partingshot": 1.8, "spore": 2.8, "willowisp": 1.6,
    "thunderwave": 1.4, "taunt": 1.4, "encore": 1.6, "allyswitch": 1.2, "coaching": 1.0,
    "pollenpuff": 1.5, "lifedew": 1.0, "beatup": 1.0,
}
PIVOT_BONUS = {"uturn": 1.35, "voltswitch": 1.35, "flipturn": 1.3, "knockoff": 1.4,
               "rapidspin": 1.25, "mortalspin": 1.3, "suckerpunch": 1.2}
ITEM_POOL = ["Leftovers", "Life Orb", "Choice Band", "Choice Specs", "Choice Scarf",
             "Focus Sash", "Assault Vest", "Heavy-Duty Boots", "Rocky Helmet", "Sitrus Berry",
             "Expert Belt", "Weakness Policy", "Lum Berry", "Booster Energy", "Black Sludge",
             "Eviolite", "Light Clay", "Air Balloon", "Covert Cloak", "Clear Amulet",
             "Loaded Dice", "White Herb", "Mental Herb", "Shell Bell", "Scope Lens",
             "Quick Claw", "Toxic Orb", "Flame Orb"]
TERA_DEFENSIVE = ["Fairy", "Steel", "Water", "Ghost", "Dragon", "Flying", "Grass"]
NATURES = {("atk", "spe"): "Jolly", ("atk", None): "Adamant", ("spa", "spe"): "Timid",
           ("spa", None): "Modest", ("def", None): "Impish", ("spd", None): "Careful",
           ("def", "spa"): "Bold", ("spd", "spa"): "Calm"}


def toid(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ======================================================== usage from the library
def library_usage(fmt: str, min_teams: int = 15):
    """A UsageStats built from the team library (public replays + sample
    teams), for formats too new to have Smogon statistics. Weighted by how
    often each team was seen. Spreads are unknown in replays (left empty)."""
    from . import library
    from .usage import UsageStats
    con = library.connect()
    try:
        teams = con.execute(
            "SELECT t.team_key, t.species, COUNT(a.replay_id) n FROM teams t LEFT JOIN appear a "
            "ON a.team_key=t.team_key WHERE t.format=? GROUP BY t.team_key", (fmt,)).fetchall()
        if len(teams) < min_teams:
            return None
        obs = defaultdict(lambda: defaultdict(Counter))
        for r in con.execute("SELECT o.team_key, o.species, o.kind, o.value FROM obs o JOIN teams t "
                             "ON t.team_key=o.team_key WHERE t.format=?", (fmt,)):
            obs[r["team_key"]][(r["species"], r["kind"])][r["value"]] += 1
    finally:
        con.close()
    data: dict = defaultdict(lambda: {"usage": 0.0, "Abilities": Counter(), "Items": Counter(),
                                      "Moves": Counter(), "Tera Types": Counter(),
                                      "Spreads": {}, "Teammates": Counter(),
                                      "Checks and Counters": {}})
    total_w = 0.0
    for t in teams:
        w = max(1, int(t["n"] or 0))
        species = json.loads(t["species"])
        total_w += w
        for sp in species:
            d = data[sp]
            d["usage"] += w
            o = obs[t["team_key"]]
            for kind, key in (("ability", "Abilities"), ("item", "Items"), ("tera", "Tera Types")):
                seen = o.get((sp, kind))
                if seen:
                    top = seen.most_common(1)[0][0]
                    d[key][toid(top)] += w
            moves = o.get((sp, "move"))
            if moves:
                for m in moves:
                    d["Moves"][toid(m)] += w
            for other in species:
                if other != sp:
                    d["Teammates"][other] += w
    out = {}
    for sp, d in data.items():
        cnt = d["usage"]
        ab = dict(d["Abilities"]) or {"__unknown__": cnt}
        scale = cnt / max(sum(ab.values()), 1e-9)
        ab = {k: v * scale for k, v in ab.items()}
        mv = dict(d["Moves"])
        if mv:
            # P(move in set): each team's revealed moves, normalised to <= 4 per set
            per = sum(mv.values()) / cnt
            if per > 4:
                mv = {k: v * 4 / per for k, v in mv.items()}
        # usage = P(species on a team), summing to ~6 over species like Smogon's
        out[sp] = {"usage": cnt / total_w, "Abilities": ab, "Items": dict(d["Items"]),
                   "Moves": mv, "Tera Types": dict(d["Tera Types"]), "Spreads": {},
                   "Teammates": dict(d["Teammates"]), "Checks and Counters": {}}
    return UsageStats(format=fmt, month="library", cutoff=0, battles=int(total_w), data=out)


# ============================================================= format knowledge
class Knowledge:
    """What PokeLab knows about one format: legal options + how it is played."""

    def __init__(self, cfg, fmt: str, sd, log=print):
        from . import appdata
        self.cfg, self.fmt, self.sd, self.log = cfg, fmt, sd, log
        self.pool = appdata.pool(fmt)
        self.meta = self.pool["format"]
        self.species = {s["name"]: s for s in self.pool["species"]}
        self.items = {i["name"]: i for i in self.pool["items"]}
        self.rules = sd.rules(fmt)
        self.item_clause = any(r.startswith("itemclause") for r in self.rules)
        self.statpoints = self.meta.get("statSystem") == "statpoints"
        self.per_stat = int(self.meta.get("perStatMax") or 252)
        self.ev_total = int(self.meta.get("evLimit") or 510) if self.meta.get("evLimit") else 510
        self._movepools: dict[str, list] = {}
        self.usage, self.usage_source = self._load_usage()

    # ---------------------------------------------------------------- data
    def _load_usage(self):
        from . import usage as usage_mod
        smog = None
        try:
            smog = usage_mod.load(self.fmt, int(self.cfg.get("meta.cutoff", 1630) or 1630), log=self.log)
        except Exception as exc:
            self.log(f"[auto] no Smogon usage stats for {self.fmt} ({exc})")
        lib = library_usage(self.fmt)
        if smog is not None and lib is not None:
            w = usage_mod.smogon_weight(smog.month)
            return (usage_mod.blend(smog, lib, w),
                    f"Smogon usage stats {smog.key} ({smog.battles:,} battles, {round(w * 100)}%) blended with "
                    f"the team library ({lib.battles} team appearances in public replays)")
        if smog is not None:
            return smog, f"Smogon usage stats {smog.key} ({smog.battles:,} battles)"
        if lib is not None:
            return lib, f"team library ({lib.battles} team appearances in public replays)"
        return None, "rules only (no usage data yet)"

    def movepool(self, sp: str) -> list[dict]:
        if sp not in self._movepools:
            from . import appdata
            self._movepools[sp] = appdata.movepool(self.fmt, sp)
        return self._movepools[sp]

    def lean(self, sp: str, moves: list[str] | None = None) -> str:
        bs = self.species[sp]["baseStats"] if sp in self.species else {}
        if moves:
            mp = {m["name"]: m for m in self.movepool(sp)}
            cats = Counter((mp.get(m) or {}).get("category") for m in moves)
            if cats["Physical"] > cats["Special"]:
                return "physical"
            if cats["Special"] > cats["Physical"]:
                return "special"
        return "physical" if bs.get("atk", 0) >= bs.get("spa", 0) else "special"

    # --------------------------------------------------------------- scoring
    @property
    def doubles(self) -> bool:
        return self.meta.get("gameType") == "doubles"

    def move_score(self, sp: str, m: dict, lean: str) -> float:
        info = self.species.get(sp) or {}
        types = info.get("types") or []
        bs = info.get("baseStats") or {}
        if self.doubles and m["id"] in DOUBLES_VALUE:
            return DOUBLES_VALUE[m["id"]]
        if m["category"] == "Status":
            return STATUS_VALUE.get(m["id"], 0.2)
        bp = m.get("basePower") or 0
        if bp <= 1:
            return 0.4
        acc = 1.0 if m.get("accuracy") is True else (m.get("accuracy") or 100) / 100
        stab = 1.5 if m["type"] in types else 1.0
        stat = bs.get("atk" if m["category"] == "Physical" else "spa", 80)
        fit = (stat / 100) * (1.0 if (m["category"] == "Physical") == (lean == "physical") else 0.45)
        prio = 1.2 if (m.get("priority") or 0) > 0 else 1.0
        spread = 1.0
        if self.doubles:
            tgt = m.get("target") or ""
            spread = 1.3 if tgt == "allAdjacentFoes" else 1.05 if tgt == "allAdjacent" else 1.0
        return bp / 80 * acc * stab * fit * prio * spread * PIVOT_BONUS.get(m["id"], 1.0)

    def best_moves(self, sp: str, have: list[str], n: int = 4) -> list[str]:
        """Greedy: strong STAB first, then new coverage types, then one good
        status move."""
        lean = self.lean(sp, have)
        pool = self.movepool(sp)
        chosen = list(have)
        types_hit = {next((m["type"] for m in pool if m["name"] == h), None) for h in have}
        scored = sorted(pool, key=lambda m: -self.move_score(sp, m, lean))
        status_taken = any(next((m["category"] for m in pool if m["name"] == h), "") == "Status"
                           for h in have)
        for m in scored:
            if len(chosen) >= n:
                break
            if m["name"] in chosen:
                continue
            if m["category"] == "Status":
                if status_taken or STATUS_VALUE.get(m["id"], 0) < 1.8:
                    continue
                status_taken = True
            elif m["type"] in types_hit and len(chosen) >= 2:
                continue
            chosen.append(m["name"])
            types_hit.add(m["type"])
        for m in scored:                                  # top up if needed
            if len(chosen) >= n:
                break
            if m["name"] not in chosen:
                chosen.append(m["name"])
        return chosen[:n]

    def spreads(self, sp: str, lean: str) -> list[tuple[str, dict, str]]:
        """Role spreads in this format's stat system: [(nature, evs, label)]."""
        big = self.per_stat
        rest = (self.ev_total - 2 * big) if self.ev_total else 4
        rest = max(0, min(rest, big if self.statpoints else 4))
        bs = (self.species.get(sp) or {}).get("baseStats") or {}
        atk = "atk" if lean == "physical" else "spa"
        fast = bs.get("spe", 0) >= 75

        def ev(**kw):
            d = dict.fromkeys(STATS, 0)
            d.update(kw)
            return d
        out = []
        if fast:
            out.append((NATURES[(atk, "spe")], ev(**{atk: big, "spe": big, "hp": rest}),
                        f"fast {atk}"))
            out.append((NATURES[(atk, None)], ev(**{atk: big, "spe": big, "hp": rest}),
                        f"strong {atk}"))
        out.append((NATURES[(atk, None)], ev(**{"hp": big, atk: big, "spd": rest}), f"bulky {atk}"))
        phys_def = bs.get("def", 0) <= bs.get("spd", 0)
        dn = NATURES[("def", None if lean == "physical" else "spa")] if phys_def else \
            NATURES[("spd", None if lean == "physical" else "spa")]
        dstat = "def" if phys_def else "spd"
        out.append((dn, ev(hp=big, **{dstat: big, ("spd" if dstat == "def" else "def"): rest}),
                    f"defensive {dstat}"))
        if not fast:
            out.append((NATURES[(atk, "spe")], ev(**{atk: big, "spe": big, "hp": rest}), "max speed"))
        return out

    # ------------------------------------------------------------ completion
    def team_forme(self, sp: str) -> tuple[str | None, str | None]:
        """A battle-only forme seen in replays ("Metagross-Mega", "Charizard-Mega-X",
        "Groudon-Primal") -> (the species a team lists, the item that changes it)."""
        parts = str(sp or "").split("-")
        for cut in range(len(parts) - 1, 0, -1):
            base = "-".join(parts[:cut])
            legal = next((n for n in self.species if toid(n) == toid(base)), None)
            if not legal:
                continue
            rest = [x.lower() for x in parts[cut:]]
            stone = None
            if rest and rest[0] in ("mega", "primal"):
                stones = [i["name"] for i in self.pool.get("items", [])
                          if legal in (i.get("megaStone") or []) and not i.get("banned")]
                suffix = rest[1].upper() if len(rest) > 1 else ""
                stones.sort(key=lambda n: (not (suffix and n.upper().endswith(" " + suffix)), n))
                stone = stones[0] if stones else None
                if not stone:
                    return None, None          # that Mega is not available in this format
            return legal, stone
        return None, None

    def complete(self, s: dict, taken_items: set[str] | None = None) -> dict:
        """Fill everything that is missing in one set (keeps what is there)."""
        s = copy.deepcopy(s or {})
        sp = s.get("species")
        if sp not in self.species:
            match = next((n for n in self.species if toid(n) == toid(sp)), None)
            if not match:
                base, stone = self.team_forme(sp)
                if not base:
                    raise ValueError(f"{sp} is not legal in {self.meta['name']}")
                match = base
                if stone and not s.get("item"):
                    s["item"] = stone          # "Metagross-Mega" is Metagross holding Metagrossite
            sp = s["species"] = match
        info = self.species[sp]
        u = self.usage if self.usage is not None and sp in self.usage.data else None
        taken = {toid(x) for x in (taken_items or ())}
        names = lambda kind, ids: self.sd.names(self.fmt, kind, list(ids)) if ids else {}
        # ability
        legal_ab = [a for a in info["abilities"].values()
                    if not (self.pool["abilities"].get(toid(a)) or {}).get("banned")]
        if not s.get("ability") or s["ability"] not in legal_ab:
            pick = None
            if u:
                d = u.dist(sp, "Abilities")
                nm = names("abilities", d)
                for aid, _ in sorted(d.items(), key=lambda kv: -kv[1]):
                    if nm.get(aid) in legal_ab:
                        pick = nm[aid]
                        break
            s["ability"] = pick or (legal_ab[0] if legal_ab else "")
        # moves
        moves = [m for m in (s.get("moves") or []) if m]
        if len(moves) < 4:
            if u:
                d = u.dist(sp, "Moves")
                nm = names("moves", d)
                legal = {m["name"] for m in self.movepool(sp)}
                lean = self.lean(sp, moves)
                info_mp = {m["name"]: m for m in self.movepool(sp)}
                for mid, _ in sorted(d.items(), key=lambda kv: -kv[1]):
                    n = nm.get(mid)
                    if not n or n in moves or n not in legal:
                        continue
                    cat = info_mp[n]["category"]
                    if cat != "Status" and (cat == "Physical") != (lean == "physical") \
                            and len(d) > 6:
                        continue
                    moves.append(n)
                    if len(moves) == 4:
                        break
            if len(moves) < 4:
                moves = self.best_moves(sp, moves)
        s["moves"] = moves[:4]
        # item
        if not s.get("item"):
            pick = None
            if u:
                d = u.dist(sp, "Items")
                nm = names("items", d)
                for iid, _ in sorted(d.items(), key=lambda kv: -kv[1]):
                    n = nm.get(iid)
                    if n and n in self.items and iid not in taken:
                        pick = n
                        break
            s["item"] = pick or self.default_item(sp, s["moves"], taken)
        # spread
        evs = s.get("evs") or {}
        if not any((evs or {}).values()):
            spread = None
            if u and u.dist(sp, "Spreads"):
                from .usage import parse_spread
                top = max(u.dist(sp, "Spreads").items(), key=lambda kv: kv[1])[0]
                nature, e = parse_spread(top)
                if max(e.values()) <= self.per_stat and sum(e.values()) <= self.ev_total:
                    spread = (nature, e)
            if spread is None:
                n_, e_, _ = self.spreads(sp, self.lean(sp, s["moves"]))[0]
                spread = (n_, e_)
            s["nature"], s["evs"] = spread
        s.setdefault("nature", "Serious")
        s["ivs"] = {k: (s.get("ivs") or {}).get(k, 31) for k in STATS}
        if self.statpoints:
            s["ivs"] = dict.fromkeys(STATS, 31)
        if self.meta.get("tera") and not s.get("teraType"):
            tt = None
            if u:
                d = u.dist(sp, "Tera Types")
                nm = names("types", d)
                if d:
                    tt = nm.get(max(d.items(), key=lambda kv: kv[1])[0])
            s["teraType"] = tt or info["types"][0]
        s.setdefault("name", "")
        s.setdefault("gender", "")
        return s

    def default_item(self, sp: str, moves: list[str], taken: set[str]) -> str:
        info = self.species.get(sp) or {}
        req = info.get("requiredItem")
        if req and req in self.items:
            return req
        for it in self.items.values():                     # a Mega Stone for this species
            if it.get("megaStone") and toid(it["name"]) not in taken and \
                    any(toid(x).startswith(toid(sp)) for x in it["megaStone"]):
                return it["name"]
        mp = {m["name"]: m for m in self.movepool(sp)}
        status = sum((mp.get(m) or {}).get("category") == "Status" for m in moves)
        prefs = ["Leftovers", "Sitrus Berry", "Life Orb", "Focus Sash", "Assault Vest",
                 "Expert Belt", "Shell Bell", "Lum Berry"] if status else \
            ["Life Orb", "Choice Scarf", "Expert Belt", "Focus Sash", "Leftovers",
             "Sitrus Berry", "Shell Bell"]
        for name in prefs:
            if name in self.items and toid(name) not in taken:
                return name
        return next((n for n in self.items if toid(n) not in taken and
                     not self.items[n].get("megaStone")), "")

    # -------------------------------------------------------------- teams
    def synth(self, seed: int):
        if self.usage is None:
            return None
        from .synth import Synthesizer
        return Synthesizer(self.usage, self.sd, self.fmt, seed=seed)

    def fill_team(self, sets: list[dict | None], size: int, rng: random.Random,
                  exclude: set[str] | None = None) -> list[dict]:
        """Complete the given (possibly partial) sets and add Pokémon up to
        `size`, keeping the team legal (species and item clauses)."""
        have = [s for s in sets if s and s.get("species")]
        species = [s["species"] for s in have]
        need = max(0, size - len(have))
        if need:
            syn = self.synth(rng.randrange(1 << 30))
            allowed = (lambda sp: sp in self.species and sp not in (exclude or ()))
            new_sp: list[str] = []
            if syn is not None:
                try:
                    team = syn.species_team(size=len(species) + need, must=tuple(species),
                                            exclude=set(exclude or ()), allowed=allowed)
                    new_sp = [x for x in team if x not in species]
                except Exception as exc:
                    self.log(f"[auto] usage-based fill failed ({exc}); using rules")
            bases = {(self.species.get(x) or {}).get("baseSpecies", x) for x in species + new_sp}
            ranked = sorted((n for n in self.species if allowed(n)),
                            key=lambda n: -sum(self.species[n]["baseStats"].values()))
            while len(new_sp) < need:
                cand = [n for n in ranked[:60] if self.species[n]["baseSpecies"] not in bases]
                if not cand:
                    break
                pick = rng.choice(cand[:25])
                new_sp.append(pick)
                bases.add(self.species[pick]["baseSpecies"])
            have += [{"species": x} for x in new_sp[:need]]
        out, taken = [], set()
        for s in have:
            c = self.complete(s, taken if self.item_clause else None)
            out.append(c)
            if c.get("item"):
                taken.add(toid(c["item"]))
        return self.repair(out)

    def repair(self, sets: list[dict], tries: int = 6) -> list[dict]:
        """Fix validator problems by re-completing the sets it names."""
        for _ in range(tries):
            probs = self.sd.validate(self.fmt, sets)
            if not probs:
                return sets
            text = " ".join(probs)
            fixed = False
            for i, s in enumerate(sets):
                if s["species"] in text or (s.get("item") and s["item"] in text):
                    taken = {toid(x.get("item")) for j, x in enumerate(sets) if j != i}
                    keep = {k: s[k] for k in ("species", "ability") if k in s}
                    if "item" in text and s.get("item") and s["item"] in text:
                        keep.pop("ability", None)
                    sets[i] = self.complete(keep, taken if self.item_clause else None)
                    fixed = True
            if not fixed:
                raise ValueError("; ".join(probs[:3]))
        probs = self.sd.validate(self.fmt, sets)
        if probs:
            raise ValueError("; ".join(probs[:3]))
        return sets

    # ---------------------------------------------------------- exploration
    def explore(self, sets: list[dict], slot: int, sweep: int, n: int) -> list[tuple[list[dict], str]]:
        """Off-meta single changes for one slot (abilities, moves from the whole
        legal move pool, items, spreads, natures, IVs, Tera), rotating with the
        sweep number so later sweeps test options earlier ones did not."""
        cur = sets[slot]
        sp = cur["species"]
        info = self.species.get(sp)
        if not info:
            return []
        lean = self.lean(sp, cur.get("moves"))
        cands: list[tuple[float, str, dict]] = []

        def add(score, why, **fields):
            cands.append((score, why, fields))
        for a in info["abilities"].values():
            if a != cur.get("ability") and not (self.pool["abilities"].get(toid(a)) or {}).get("banned"):
                add(1.0, f"{sp}: ability {cur.get('ability')} -> {a}", ability=a)
        pool = self.movepool(sp)
        have = cur.get("moves") or []
        mp = {m["name"]: m for m in pool}
        weakest = sorted(range(len(have)), key=lambda i: self.move_score(sp, mp[have[i]], lean)
                         if have[i] in mp else -1)
        options = sorted((m for m in pool if m["name"] not in have),
                         key=lambda m: -self.move_score(sp, m, lean))[:24]
        for rank, m in enumerate(options):
            for wi in weakest[:2]:
                mv = list(have)
                mv[wi] = m["name"]
                add(0.9 - rank * 0.02, f"{sp}: move {have[wi]} -> {m['name']}", moves=mv)
        taken = {toid(s.get("item")) for j, s in enumerate(sets) if j != slot} \
            if self.item_clause else set()
        items = [i for i in ITEM_POOL if i in self.items]
        items += [i["name"] for i in self.items.values() if i.get("megaStone") and
                  any(toid(x).startswith(toid(sp)) for x in i["megaStone"])]
        for it in items:
            if it != cur.get("item") and toid(it) not in taken:
                add(0.8, f"{sp}: item {cur.get('item') or 'none'} -> {it}", item=it)
        for nature, evs, label in self.spreads(sp, lean):
            if evs != cur.get("evs") or nature != cur.get("nature"):
                add(0.85, f"{sp}: spread -> {label} ({nature})", nature=nature, evs=evs)
        if not self.statpoints:
            ivs = dict(cur.get("ivs") or dict.fromkeys(STATS, 31))
            phys = any((mp.get(m) or {}).get("category") == "Physical" for m in have)
            if not phys and ivs.get("atk", 31) == 31:
                add(0.6, f"{sp}: 0 Attack IVs (less Foul Play / confusion damage)",
                    ivs={**ivs, "atk": 0})
            if "Trick Room" in have or "Gyro Ball" in have:
                if ivs.get("spe", 31) == 31:
                    add(0.7, f"{sp}: 0 Speed IVs", ivs={**ivs, "spe": 0})
        if self.meta.get("tera"):
            for t in list(dict.fromkeys(info["types"] + TERA_DEFENSIVE)):
                if t != cur.get("teraType"):
                    add(0.55, f"{sp}: Tera {cur.get('teraType') or 'none'} -> {t}", teraType=t)
        cands.sort(key=lambda c: -c[0])
        if not cands:
            return []
        start = (sweep * n) % len(cands)
        window = (cands[start:] + cands[:start])[:n]
        out = []
        for _, why, fields in window:
            new = copy.deepcopy(sets)
            new[slot].update(copy.deepcopy(fields))
            out.append((new, why))
        return out


# ===================================================================== field
def build_field(cfg, fmt: str, K: Knowledge, opponents: dict, log=print):
    """Opponents: the format's most played library teams (weighted by how often
    they appear in public replays) plus sample teams; synthetic teams from
    usage fill a thin library. Or exactly the teams the user picked."""
    from . import field as fieldmod
    from . import library
    from .teams import normalize_export
    rng = random.Random(stable_seed(fmt, "field"))
    picked = list((opponents or {}).get("keys") or [])
    if picked:
        rows = [library.team(k) for k in picked]
        weights = {r["team_key"]: 1.0 for r in rows}
    else:
        res = library.search(fmt, sort="played", limit=60)
        rows = [library.team(t["team_key"]) for t in res["teams"]]
        weights = {r["team_key"]: max(1, int(r.get("n") or 0)) for r in rows}
        try:      # games in organised best-of-3 matches count twice: closer to tournament play
            mc = library.match_counts(fmt)
            for k in weights:
                weights[k] += mc.get(k, 0)
        except Exception:  # noqa: BLE001
            pass
        # curated full teams (Smogon samples, VGCPastes) appear once each: give them a typical weight
        samples = [r for r in rows if any(x in (r.get("source") or "") for x in ("sample", "paste"))]
        if samples:
            med = sorted(weights.values())[len(weights) // 2]
            for r in samples:
                weights[r["team_key"]] = max(weights[r["team_key"]], med)
    u = K.usage
    if not picked and u is not None and "Smogon" in (K.usage_source or ""):
        # Smogon's ladder usage nudges the replay counts: teams of widely used
        # Pokémon count more (factor 0.5-2, square root of the relative usage).
        mean = lambda sps: sum(u.usage(x) for x in sps) / max(1, len(sps))
        base = sum(mean(r["species"]) for r in rows) / max(1, len(rows)) or 1e-9
        for r in rows:
            f = (mean(r["species"]) / base) ** 0.5 if base > 0 else 1.0
            weights[r["team_key"]] *= max(0.5, min(2.0, f))
    teams = []
    for r in rows:
        try:
            sets = r["sets"] or likely_sets(r, K)
            sets = K.repair([K.complete(s) for s in sets])
        except Exception as exc:
            log(f"[field] skipped a library team ({exc})")
            continue
        src = "pkmn" if "sample" in (r.get("source") or "") else "replay"
        name = r.get("name") or " / ".join(r["species"][:3])
        teams.append(fieldmod.FieldTeam(0, name, src, "meta", sets, K.sd.export(sets),
                                        author=r.get("author") or "",
                                        weight=float(weights[r["team_key"]])))
    if not picked and len(teams) < 12:
        syn = K.synth(rng.randrange(1 << 30))
        tries = 0
        while syn is not None and len(teams) < 12 and tries < 40:
            tries += 1
            sets = syn.team()
            if sets:
                teams.append(fieldmod.FieldTeam(0, "synthetic: " + " / ".join(
                    s["species"] for s in sets[:3]), "synthetic", "meta", sets, K.sd.export(sets),
                    weight=1.0))
    if not teams:
        raise RuntimeError(f"no opponent teams for {fmt}: the library is empty and there are "
                           "no usage statistics yet")
    if not picked and len(teams) >= 4:
        order = list(range(len(teams)))
        rng.shuffle(order)
        for i in order[:max(1, round(len(teams) * 0.25))]:
            teams[i].holdout = True
    else:
        for t in teams:       # the user's chosen opponents are both search and final set
            t.holdout = False
    for hold in (False, True):
        split = [t for t in teams if t.holdout == hold]
        tot = sum(t.weight for t in split) or 1
        for t in split:
            t.weight = t.weight / tot
    for i, t in enumerate(teams):
        t.idx = i
        t.export = normalize_export(t.export)
        t.team_id = hashlib.sha256(t.export.encode()).hexdigest()[:12]
    meta = {"format": fmt, "source": "library" if not picked else "chosen teams",
            "usage": None, "knowledge": K.usage_source, "teams": len(teams),
            "chosen": bool(picked), "built_at": _now()}
    vh = hashlib.sha256(json.dumps([t.team_id for t in teams]).encode()).hexdigest()[:8]
    fid = f"{fmt}-auto-{datetime.now():%Y%m%d}-{vh}"
    f = fieldmod.Field(fid, fmt, teams, {"meta": 1.0},
                       "chosen by you" if picked else "weighted by appearances in public replays",
                       meta)
    fieldmod.save(cfg, f)
    return f


def likely_sets(team_row: dict, K: Knowledge) -> list[dict]:
    """A library team's most likely sets: what its replays revealed, the rest
    completed from the format's usage (Knowledge.complete)."""
    out = []
    for sp in team_row["species"]:
        rev = (team_row.get("revealed") or {}).get(sp) or {}
        top = lambda kind: max(rev[kind].items(), key=lambda kv: kv[1])[0] if rev.get(kind) else None
        moves = [m for m, _ in sorted((rev.get("move") or {}).items(), key=lambda kv: -kv[1])][:4]
        s = {"species": sp, "moves": moves}
        if top("ability"):
            s["ability"] = top("ability")
        item = top("item")
        if item:
            s["item"] = item
        if top("tera"):
            s["teraType"] = top("tera")
        out.append(s)
    return out


# ===================================================================== start
def start(cfg, fmt: str, sets: list[dict | None], locks: dict | None = None,
          opponents: dict | None = None, budget_s: float | None = None, name: str = "",
          params: dict | None = None, settings: dict | None = None, log=print) -> "sm.Session":
    """Create an auto-train session (the caller runs it)."""
    from . import appdata, library
    from .sdtools import ShowdownTools
    meta = appdata.format_meta(fmt)
    if meta["status"] not in ("ready", "other"):
        why = {"unsupported": "only singles and doubles formats can be trained "
                              "(not triples, multi battles or free-for-all)",
               "random": "random-battle formats generate their own teams"}.get(
            meta["status"], "this format is not supported for training")
        raise ValueError(f"{meta['name']}: {why}")
    cfg.set("battle_format", fmt)
    locks = {int(k): v for k, v in (locks or {}).items() if v}
    st = library.crawl_status(fmt)
    if int(st.get("replays") or 0) < 60:
        log("[auto] reading recent public replays of this format (first time only)")
        if library.crawl_active(fmt):
            # the app's library is already reading this format: wait for it instead of a second crawl
            waited, last = 0, -1
            while library.crawl_active(fmt) and waited < 900:
                n = int(library.crawl_status(fmt).get("replays") or 0)
                if n >= 150:
                    break
                if n != last:
                    log(f"[library] read {n} of 150 replays")
                    last = n
                time.sleep(3)
                waited += 3
        if int(library.crawl_status(fmt).get("replays") or 0) < 150:
            library.crawl(fmt, target=150, log=log)
    size = int(meta.get("maxTeamSize") or 6)
    with ShowdownTools(cfg) as sd:
        K = Knowledge(cfg, fmt, sd, log)
        log(f"[auto] how this format is played: {K.usage_source}")
        given = [s for s in (sets or []) if s and s.get("species")]
        input_export = None
        if len(given) == size:
            try:
                if not sd.validate(fmt, given):
                    input_export = sd.export(given)
            except Exception:
                pass
        rng = random.Random(stable_seed(fmt, json.dumps(sets, sort_keys=True, default=str)))
        team = K.fill_team(list(sets or []), size, rng)
        export = sd.export(team)
        locked = {i: v for i, v in locks.items() if i < len(team)}
        cons = {"must_include": [team[i]["species"] for i in locked]}
        lock_fields = {}
        for i, kind in locked.items():
            if kind == "set":
                s = team[i]
                lock_fields[s["species"]] = {k: s[k] for k in
                                             ("item", "ability", "moves", "nature", "evs")
                                             if s.get(k) not in (None, "")}
        if lock_fields:
            cons["lock"] = lock_fields
        f = build_field(cfg, fmt, K, opponents or {"kind": "meta"}, log=log)
        log(f"[auto] opponents: {len(f.teams)} teams ({f.share_source}); "
            f"{len(f.split(True))} kept aside for the final measurement")
    state = {"phase": "init", "constraints": cons, "route": 0, "routes": [],
             "routes_without_gain": 0, "input_key": None, "filled": export,
             "knowledge": K.usage_source, "locks": {str(k): v for k, v in locked.items()},
             "format_name": meta["name"], "game_type": meta.get("gameType"),
             "input_species": [x["species"] for x in given]}
    s = sm.Session.create(cfg, "auto", name=name or f"{meta['name']} team",
                          budget_s=budget_s,
                          params={**PARAMS, **settings_params(settings), **(params or {}),
                                  "overrides": dict(params or {})},
                          team_export=export,
                          field_id=f.field_id, state=state, log=log)
    if input_export:
        s.state["input_key"] = s.add_candidate(input_export, parent=None, change="your team")
    s.save()
    return s


# ====================================================================== mode
class AutoMode(OptimizeMode):
    """OptimizeMode per route + routes + a final fresh measurement."""

    def __init__(self, s):
        super().__init__(s)
        self._K = None
        # Settings saved with the session (they may have been changed since it began).
        self.p = {**self.p, **settings_params(self.p.get("settings")),
                  **(self.p.get("overrides") or {})}     # explicit parameters win
        alpha = float(self.p.get("meta_alpha", 1.0))
        if abs(alpha - 1.0) > 1e-9 and self.w:
            raw = {o: max(w, 1e-12) ** alpha for o, w in self.w.items()}
            tot = sum(raw.values()) or 1.0
            self.w = {o: v / tot for o, v in raw.items()}
        self._patch_rewards()

    def _patch_rewards(self) -> None:
        """Score battles by the reward settings (instead of win/loss only)."""
        rw = self.p.get("reward") or {}
        if not (rw.get("margin") or rw.get("speed")):
            return
        s = self.s
        try:
            from . import appdata
            meta = appdata.format_meta(s.row["format"])
        except Exception:
            meta = {}
        size = int(meta.get("pickedTeamSize") or meta.get("maxTeamSize") or 6)
        doubles = meta.get("gameType") == "doubles"
        score = lambda r: battle_reward(r["won"], r["turns"], r["my_remaining"], r["opp_remaining"],
                                        rw, size, doubles)

        def records(cand, purposes=None, all_epochs=False):
            q = ("SELECT b.matchup_id m, b.won, b.turns, b.my_remaining, b.opp_remaining FROM battles b "
                 "JOIN session_jobs j ON j.job_id=b.job_id WHERE j.session_id=? AND "
                 "j.candidate_key=? AND b.won IS NOT NULL")
            args = [s.id, cand]
            if purposes:
                q += f" AND j.purpose IN ({','.join('?' * len(purposes))})"
                args += list(purposes)
            if not all_epochs:
                q += " AND j.epoch=?"
                args.append(s.row.get("epoch") or 0)
            out: dict = {}
            for r in s.con.execute(q, args):
                rec = out.setdefault(r["m"], sm.Record(0, 0))
                rec.wins += score(r)
                rec.n += 1
            return out

        def job_results(job_id):
            return [score(r) for r in s.con.execute(
                "SELECT won, turns, my_remaining, opp_remaining FROM battles WHERE job_id=? AND "
                "won IS NOT NULL ORDER BY rowid", (job_id,))]
        s.records = records
        s.job_results = job_results

    # ------------------------------------------------------ keep my Pokémon
    def _sprt(self):
        t = super()._sprt()
        km = float(self.p.get("keep_margin") or 0)
        ch = self.s.state.get("challenger")
        if km > 0 and ch and self._drops_input(ch):
            return SPRT(delta0=km, delta1=t.delta1 + km, alpha=t.alpha, beta=t.beta, base=t.base,
                        max_pairs=t.max_pairs)
        return t

    def _drops_input(self, cand: str) -> bool:
        st, s = self.s.state, self.s
        inputs = set(st.get("input_species") or [])
        if not inputs:
            return False
        ref = st.get("champion") if st.get("phase") == "route_duel" else st.get("incumbent")
        before = set(species_of_export(s.candidate_export(ref))) if ref else set()
        after = set(species_of_export(s.candidate_export(cand)))
        return bool((before - after) & inputs)

    @property
    def K(self) -> Knowledge:
        if self._K is None:
            self._K = Knowledge(self.s.cfg, self.s.row["format"], self.sd, log=self.s.log)
        return self._K

    def _usage(self):
        return self.K.usage

    # ---------------------------------------------------------------- plan
    def _time_nearly_up(self) -> bool:
        b = self.s.row.get("budget_s")
        return bool(b) and float(self.s.row.get("used_s") or 0) >= 0.85 * float(b)

    def plan(self, workers: int):
        st = self.s.state
        if st.get("phase") not in ("final", "finished") and self._time_nearly_up():
            st["champion"] = st.get("champion") or st.get("incumbent")
            st["stopped_by_time"] = True
            st["phase"] = "final"
            used = float(self.s.row.get("used_s") or 0)
            self.s.save(budget_s=used + 1800)      # room for the final measurement
            self.s.log("[auto] time limit reached: measuring the best team found so far")
        while True:
            ph = st.get("phase", "init")
            if ph == "route_duel":
                jobs = self._route_duel(workers)
                if jobs is not None:
                    return jobs
                continue
            if ph == "final" and not st.get("bring_done") and self._bring_wanted():
                st["phase"] = "bring"
                continue
            if ph == "bring":
                jobs = self._bring()
                if jobs is not None:
                    return jobs
                continue
            if ph == "final":
                jobs = self._final()
                if jobs is not None:
                    return jobs
                continue
            if ph == "finished":
                self.s.save(champion_key=st["champion"])
                return None
            if ph == "reopen":                 # continue a finished training (new settings)
                self._reopen()
                continue
            if ph == "done":                   # OptimizeMode finished this route
                self._route_end()
                continue
            jobs = super().plan(workers)
            if jobs is not None:
                return jobs
            if st.get("phase") == "done":
                continue
            return None

    # -------------------------------------------------------------- slots
    def _locked_slot(self, sets, slot) -> bool:
        from .constraints import Constraints
        c = Constraints.from_dict(self.s.state.get("constraints") or {})
        lf = c.locked_fields(sets[slot]["species"])
        return bool(lf) and {"moves", "item"} <= lf

    def _start_slot(self) -> bool:
        st, s = self.s.state, self.s
        inc = st["incumbent"]
        sets = self.sd.import_text(s.candidate_export(inc))
        if st["slot"] >= len(sets):
            return False
        slot = self._slot()
        if slot >= len(sets) or self._locked_slot(sets, slot):
            return False
        from .neighbours import neighbours

        def safe(make, what):
            # A problem with one kind of change skips it for this slot, never ends the training.
            try:
                return make()
            except Exception as exc:  # noqa: BLE001
                s.log(f"[auto] slot {slot + 1}: {what} skipped ({type(exc).__name__}: {exc})")
                return []
        raw = safe(lambda: neighbours(sets, slot, usage=self._usage(), sd=self.sd, fmt=s.row["format"],
                                      space={}, max_n=int(self.p["max_neighbours"]),
                                      threshold=float(self.p["candidate_threshold"])), "set changes")
        raw = raw[: int(self.p["max_neighbours"])]
        explore = safe(lambda: self.K.explore(sets, slot, int(st.get("sweep", 0)) + 3 * int(st.get("route", 0)),
                                              int(self.p["explore_neighbours"])), "unusual options")
        swaps = safe(lambda: self._swap_neighbours(sets, slot), "other Pokémon")
        from .constraints import Constraints
        c = Constraints.from_dict(st.get("constraints") or {})
        keys, illegal = [], 0
        for new_sets, why in swaps + raw + explore:
            try:
                new_sets = c.apply_locks(new_sets)
                if c.check_locks(new_sets):
                    continue
                if self.sd.validate(s.row["format"], new_sets):
                    illegal += 1
                    continue
                export = self.sd.export(new_sets)
            except Exception as exc:  # noqa: BLE001
                s.log(f"[auto] skipped {why}: {exc}")
                continue
            k = s.add_candidate(export, parent=inc, change=why, slot=slot)
            if k != inc and k not in keys:
                keys.append(k)
        s.event("slot", {"sweep": st["sweep"], "route": st.get("route", 0), "slot": slot,
                         "species": sets[slot]["species"], "neighbours": len(keys),
                         "species_swaps": len(swaps), "explore": len(explore),
                         "illegal_dropped": illegal})
        s.log(f"[auto] route {st.get('route', 0)+1} sweep {st['sweep']+1} slot {slot+1} "
              f"({sets[slot]['species']}): testing {len(keys)} changes")
        if not keys:
            return False
        st.update(phase="screen", neighbours=keys, screen_used=0)
        return True

    def _swap_neighbours(self, sets, slot):
        if self._usage() is None:
            return self._rule_swaps(sets, slot)
        out = super()._swap_neighbours(sets, slot)
        done = []
        for new, why in out:
            try:
                done.append((self.K.repair([self.K.complete(x) for x in new]), why))
            except ValueError as exc:          # one bad candidate must not end the training
                self.s.log(f"[auto] skipped {why}: {exc}")
        return done

    def _rule_swaps(self, sets, slot):
        from .constraints import Constraints
        c = Constraints.from_dict(self.s.state.get("constraints") or {})
        cur = sets[slot]["species"]
        if cur in c.must_include:
            return []
        rng = random.Random(stable_seed(self.s.id, "swap", str(self.s.state.get("step"))))
        bases = {self.K.species.get(x["species"], {}).get("baseSpecies") for x in sets}
        cand = [n for n, i in self.K.species.items() if i["baseSpecies"] not in bases]
        cand.sort(key=lambda n: -sum(self.K.species[n]["baseStats"].values()))
        out = []
        for sp in rng.sample(cand[:80], min(int(self.p["swap_candidates"]), len(cand[:80]))):
            new = [dict(x) for x in sets]
            taken = {toid(x.get("item")) for j, x in enumerate(sets) if j != slot}
            new[slot] = self.K.complete({"species": sp}, taken if self.K.item_clause else None)
            out.append((new, f"swap {cur} -> {sp} (exploring)"))
        return out

    # -------------------------------------------------------------- routes
    def _route_end(self) -> None:
        st, s = self.s.state, self.s
        inc = st["incumbent"]
        est = weighted_estimate(s.records(inc), self.w)
        st["routes"].append({"route": st.get("route", 0), "best": inc,
                             "estimate": est, "sweeps": st.get("sweep", 0) + 1})
        s.event("route_end", {"route": st.get("route", 0), "best": inc, "estimate": est})
        if not st.get("champion"):
            st["champion"] = inc
            s.log("[auto] the first route reached a local optimum")
            self._next_route()
            return
        if inc == st["champion"]:
            st["routes_without_gain"] = st.get("routes_without_gain", 0) + 1
            self._next_route()
            return
        champ_est = weighted_estimate(s.records(st["champion"]), self.w)
        st.update(phase="route_duel", challenger=inc,
                  base=champ_est[0] if champ_est else 0.5, challenge_started=st["step"])
        s.log(f"[auto] route {st.get('route', 0)+1} ended; its best team now has to beat the "
              "overall best in a fair head-to-head test")

    def _route_duel(self, workers: int):
        st, s = self.s.state, self.s
        test = self._sprt()
        pairs, ca, cb = self._duel_counts(st["challenger"], st["champion"])
        decision = test.decide(ca, cb, pairs)
        if decision == "continue":
            jobs = []
            for _ in range(max(1, workers // 2)):
                g = uuid.uuid4().hex[:10]
                opp = s.pick_opponent(self.w)
                k = int(self.p["job_size"])
                for cand in (st["challenger"], st["champion"]):
                    jobs.append({"purpose": "route", "cand": cand, "opp": opp, "k": k, "group": g})
            return jobs
        won = decision == "accept"
        s.event("route_duel", {"route": st.get("route", 0), "challenger": st["challenger"],
                               "champion": st["champion"], "pairs": pairs,
                               "challenger_only_wins": ca, "champion_only_wins": cb,
                               "decision": decision})
        if won:
            s.log(f"[auto] route {st.get('route', 0)+1} found a better team ({ca} vs {cb} "
                  f"in {pairs} paired battles); it is the new best")
            st["champion"] = st["challenger"]
            st["routes_without_gain"] = 0
            s.save(champion_key=st["champion"])
        else:
            s.log(f"[auto] route {st.get('route', 0)+1} did not beat the best team "
                  f"({ca} vs {cb} in {pairs} paired battles)")
            st["routes_without_gain"] = st.get("routes_without_gain", 0) + 1
        st.pop("challenger", None)
        self._next_route()
        return None

    def _duel_counts(self, a: str, b: str) -> tuple[int, int, int]:
        st, s = self.s.state, self.s
        rows = s.con.execute(
            "SELECT pair_group, candidate_key, job_id FROM session_jobs WHERE session_id=? "
            "AND purpose='route' AND step>=? AND pair_group IS NOT NULL",
            (s.id, st.get("challenge_started", 0))).fetchall()
        groups: dict = {}
        for r in rows:
            groups.setdefault(r["pair_group"], {})[r["candidate_key"]] = r["job_id"]
        pairs = ca = cb = 0
        for g in groups.values():
            if a in g and b in g:
                n, x, y = pair_counts(s.job_results(g[a]), s.job_results(g[b]))
                pairs, ca, cb = pairs + n, ca + x, cb + y
        return pairs, ca, cb

    def _next_route(self) -> None:
        st, s = self.s.state, self.s
        nxt = int(st.get("route", 0)) + 1
        stop = (st.get("routes_without_gain", 0) >= int(self.p["routes_without_gain"]) or
                nxt >= int(self.p["max_routes"]))
        if stop:
            s.log(f"[auto] search finished after {nxt} route(s); measuring the best team on "
                  "fresh battles against opponents it never trained against")
            st["phase"] = "final"
            return
        kind = "rebuild" if nxt % 2 == 1 else "fresh"
        champ_sets = self.sd.import_text(s.candidate_export(st["champion"]))
        from .constraints import Constraints
        c = Constraints.from_dict(st.get("constraints") or {})
        locked = [x for x in champ_sets if x["species"] in c.must_include]
        rest = [x for x in champ_sets if x["species"] not in c.must_include]
        rng = random.Random(stable_seed(s.id, "route", str(nxt)))
        keep = locked[:]
        if kind == "rebuild" and rest:
            k = max(1, int(len(rest) * float(self.p["route_keep"])))
            keep += rng.sample(rest, min(k, len(rest)))
        exclude = {x["species"] for x in rest if x not in keep}
        try:
            team = self.K.fill_team([dict(x) for x in keep], len(champ_sets), rng, exclude=exclude)
            team = c.apply_locks(team)
        except Exception as exc:
            s.log(f"[auto] could not build a team for route {nxt+1} ({exc}); finishing")
            st["phase"] = "final"
            return
        key = s.add_candidate(self.sd.export(team), parent=st["champion"],
                              change=f"route {nxt+1} ({kind}): new start")
        s.log(f"[auto] route {nxt+1} ({'keeps half of the best team' if kind == 'rebuild' else 'keeps only your locked Pokémon'}): "
              + ", ".join(x["species"] for x in team))
        st.update(route=nxt, incumbent=key, phase="init", sweep=0, slot=0, improved=False)
        st.pop("neighbours", None)

    def _reopen(self) -> None:
        st, s = self.s.state, self.s
        champ = st.get("champion") or st.get("incumbent")
        for k in ("result", "final_planned", "final_started", "stopped_by_time", "challenger",
                  "neighbours", "bring", "bring_plan", "bring_done"):
            st.pop(k, None)
        st.update(incumbent=champ, champion=champ, route=int(st.get("route", 0)) + 1,
                  phase="init", sweep=0, slot=0, improved=False, routes_without_gain=0)
        s.event("reopen", {"settings": self.p.get("settings")})
        s.log("[auto] continuing from the best team with the new settings")

    # ------------------------------------------------------- bring N of 6
    def _bring_wanted(self) -> bool:
        """Team preview formats where only some Pokémon are brought (VGC 4 of 6, BSS 3 of 6)."""
        pick = int(self.K.meta.get("pickedTeamSize") or 0)
        champ = self.s.state.get("champion") or self.s.state.get("incumbent")
        if not pick or not champ or self.p.get("bring_off"):
            return False
        return pick < len(species_of_export(self.s.candidate_export(champ)))

    def _base_engine(self) -> str:
        return self.s.row.get("my_engine") or self.s.cfg.get("engines.my_seat") or "scripted"

    def _planned_engine(self, cand: str, opp_export: str) -> str | None:
        from . import bring as B
        e = B.nearest_plan(self.s.state.get("bring_plan") or [], species_of_export(opp_export))
        if not e:
            return None
        order = B.order_string(species_of_export(self.s.candidate_export(cand)), e["bring"], e["lead"])
        return B.with_preview(self._base_engine(), order)

    def _mon_info(self, sp: str, moves: list[str] | None = None) -> dict | None:
        from . import bring as B
        sps = self.K.species
        info = sps.get(sp) or next((v for k, v in sps.items() if B.toid(k) == B.toid(sp)), None)
        if not info:
            return None
        out = {"species": sp, "types": info.get("types") or [], "spe": (info.get("baseStats") or {}).get("spe", 0)}
        if moves is not None:
            mp = {B.toid(m["name"]): m for m in self.K.movepool(sp)} if moves else {}
            out["moves"] = [mp[B.toid(m)] for m in moves if B.toid(m) in mp]
            out["move_ids"] = [B.toid(m) for m in moves]
        return out

    def _arm_result(self, cand: str, opp: str, engine: str | None) -> tuple[int, int]:
        r = self.s.con.execute(
            "SELECT COALESCE(SUM(b.won),0), COUNT(*) FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
            "WHERE j.session_id=? AND j.purpose='bring' AND j.candidate_key=? AND j.matchup_id=? "
            "AND COALESCE(j.my_engine,'')=? AND j.epoch=? AND b.won IS NOT NULL",
            (self.s.id, cand, opp, engine or "", self.s.row.get("epoch") or 0)).fetchone()
        return int(r[0]), int(r[1])

    def _bot_choice(self, cand: str, opp: str, pick: int, leads: int) -> dict | None:
        """What the bot itself brought and led in its battles against `opp` (from the
        simulator's input logs: ">p1 team 1, 2, 4, 5" in the bot's own team order)."""
        from collections import Counter
        team = species_of_export(self.s.candidate_export(cand))
        seen = Counter()
        for r in self.s.con.execute(
                "SELECT b.log_path, b.my_username FROM battles b JOIN session_jobs j ON j.job_id=b.job_id "
                "WHERE j.session_id=? AND j.purpose='bring' AND j.candidate_key=? AND j.matchup_id=? "
                "AND COALESCE(j.my_engine,'')='' LIMIT 12", (self.s.id, cand, opp)):
            try:
                d = json.loads(Path(r["log_path"]).read_text("utf-8"))
                lines = d.get("inputLog") or []
                side = next(ln.split()[1] for ln in lines if ln.startswith(">player ") and
                            f'"name":"{r["my_username"]}"' in ln.replace(" ", ""))
                nums = next(ln.split(" team ", 1)[1] for ln in lines if ln.startswith(f">{side} team "))
                idx = [int(x) - 1 for x in re.findall(r"\d+", nums)][:pick]
                chosen = [team[i] for i in idx]
                seen[(tuple(chosen[:leads]), tuple(sorted(chosen)))] += 1
            except (OSError, ValueError, StopIteration, IndexError, TypeError):
                continue
        if not seen:
            return None
        (lead, bring), _ = seen.most_common(1)[0]
        return {"bring": [*lead, *[x for x in bring if x not in lead]], "lead": list(lead)}

    def _bring(self):
        """Choose what to bring and lead against each common opponent, with real battles.

        Round 1: the bot's own choice and the most promising choices by type matchup.
        Round 2: the two best and the bot's own choice again. A choice is kept only
        when it beats the bot's own choice clearly (one-sided p below bring_p)."""
        from . import bring as B
        st, s = self.s.state, self.s
        b = st.get("bring")
        champ = st.get("champion") or st.get("incumbent")
        if not b or b.get("champion") != champ:
            pick = int(self.K.meta.get("pickedTeamSize"))
            leads = 2 if self.K.doubles else 1
            teams, _ = s.opponents(False)
            n_opp = int(self.p["bring_opponents"]) if not st.get("stopped_by_time") else 3
            opps = [o for o in sorted(self.w, key=lambda o: (-self.w[o], o)) if o in teams][:n_opp]
            my_sets = self.sd.import_text(s.candidate_export(champ))
            mine = [x for x in (self._mon_info(z["species"], z.get("moves") or []) for z in my_sets) if x]
            chart = B.type_chart()
            entries = []
            for o in opps:
                osp = species_of_export(teams[o].export)
                oinfo = [x for x in (self._mon_info(sp) for sp in osp) if x]
                opts = B.options(mine, oinfo, pick, leads, chart, top=int(self.p["bring_arms"]))
                arms = [{"label": "auto", "engine": None}] + [
                    {"label": "+".join(x["lead"]) + " | " + "+".join(x["bring"]), "bring": x["bring"],
                     "lead": x["lead"], "score": x["score"],
                     "engine": B.with_preview(self._base_engine(),
                                              B.order_string([z["species"] for z in my_sets], x["bring"], x["lead"]))}
                    for x in opts]
                entries.append({"opp": o, "weight": round(self.w[o], 4), "opp_species": osp, "arms": arms})
            b = st["bring"] = {"champion": champ, "round": 1, "entries": entries, "pick": pick, "leads": leads}
            s.log(f"[auto] choosing which {pick} to bring" + (" and which two lead" if leads == 2 else " and the lead")
                  + f" against the {len(entries)} most common opponents")
            k = int(self.p["bring_k1"])
            return [{"purpose": "bring", "cand": champ, "opp": e["opp"], "k": k, "group": uuid.uuid4().hex[:10],
                     "my_engine": a["engine"]} for e in entries for a in e["arms"]]

        def scored(e):
            for a in e["arms"]:
                a["w"], a["n"] = self._arm_result(champ, e["opp"], a["engine"])
            return sorted(e["arms"], key=lambda a: -(a["w"] + 1) / (a["n"] + 2))

        if b["round"] == 1:
            b["round"] = 2
            k = int(self.p["bring_k2"])
            jobs = []
            for e in b["entries"]:
                ranked = [a for a in scored(e) if a["label"] != "auto"][:2]
                e["finalists"] = ["auto"] + [a["label"] for a in ranked]
                jobs += [{"purpose": "bring", "cand": champ, "opp": e["opp"], "k": k,
                          "group": uuid.uuid4().hex[:10], "my_engine": a["engine"]}
                         for a in e["arms"] if a["label"] in e["finalists"]]
            return jobs

        plan, kept = [], 0
        for e in b["entries"]:
            ranked = scored(e)
            auto = next(a for a in e["arms"] if a["label"] == "auto")
            best = next((a for a in ranked if a["label"] in e.get("finalists", [])), ranked[0])
            p = B.one_sided_p(best["w"], best["n"], auto["w"], auto["n"]) if best is not auto else 1.0
            adopted = best is not auto and p < float(self.p["bring_p"])
            kept += adopted
            # What to tell a player: the clear winner, else the best-scoring choice tested
            # (the bot's own pick when that did best), marked as not clearly better.
            bot = self._bot_choice(champ, e["opp"], b["pick"], b["leads"])
            rec = best if best is not auto else (bot or next((a for a in ranked if a is not auto), None))
            plan.append({"opp": e["opp"], "weight": e["weight"], "opp_species": e["opp_species"],
                         "bring": best.get("bring") if adopted else None,
                         "lead": best.get("lead") if adopted else None, "adopted": adopted,
                         "recommend": {"bring": (rec or {}).get("bring"), "lead": (rec or {}).get("lead"),
                                       "source": "tested" if best is not auto else "bot",
                                       "clear": adopted} if rec else None,
                         "bot": bot,
                         "rate": [best["w"], best["n"]], "auto": [auto["w"], auto["n"]], "p": round(p, 4),
                         "tested": [{"bring": a.get("bring"), "lead": a.get("lead"), "w": a["w"], "n": a["n"],
                                     "auto": a["label"] == "auto"} for a in ranked]})
        st["bring_plan"] = plan
        st["bring_done"] = True
        st["phase"] = "final"
        s.event("bring", {"plan": plan})
        s.log(f"[auto] team preview: a chosen bring beats the bot's own choice against {kept} of "
              f"{len(plan)} opponents; against the others the bot keeps choosing")
        return None

    # --------------------------------------------------------------- final
    def _final(self):
        st, s = self.s.state, self.s
        hold, hw = s.opponents(True)
        if not hw:
            hold, hw = s.opponents(False)
        arms = [st["champion"]] + ([st["input_key"]] if st.get("input_key") and
                                   st["input_key"] != st["champion"] else [])
        k = int(self.p["final_battles_per_opp"])
        if not st.get("final_planned"):
            st["final_planned"] = True
            st["final_started"] = st["step"]
            jobs, planned = [], 0
            for o in sorted(hw):
                g = uuid.uuid4().hex[:10]
                for cand in arms:
                    j = {"purpose": "final", "cand": cand, "opp": o, "k": k, "group": g}
                    if cand == st["champion"]:     # the trained team plays with its bring plan
                        eng = self._planned_engine(cand, hold[o].export)
                        if eng:
                            j["my_engine"] = eng
                            planned += 1
                    jobs.append(j)
            st["final_bring_used"] = planned
            return jobs
        res = {}
        for cand in arms:                       # the headline is the plain win rate
            recs = sm.Session.records(s, cand, ("final",))
            res[cand] = weighted_estimate(recs, hw)
        st["result"] = {
            "champion": st["champion"], "input": st.get("input_key"),
            "champion_estimate": res.get(st["champion"]),
            "input_estimate": res.get(st.get("input_key")) if st.get("input_key") else None,
            "holdout_teams": len(hw), "battles_per_team": k,
            "routes": len(st.get("routes", [])),
            "routes_without_gain": st.get("routes_without_gain", 0),
            "stopped_by_time": bool(st.get("stopped_by_time")),
            "settings": self.p.get("settings"),
            "bring_plan_used": st.get("final_bring_used", 0) if st.get("bring_plan") else None,
            "effect": float(self.p["sprt"]["delta1"]),
            "accepted_changes": s.con.execute(
                "SELECT COUNT(*) FROM session_candidates WHERE session_id=? AND status='accepted'",
                (s.id,)).fetchone()[0],
            "tested_changes": s.con.execute(
                "SELECT COUNT(*) FROM session_candidates WHERE session_id=?", (s.id,)).fetchone()[0],
            "finished_at": _now(),
        }
        s.event("result", st["result"])
        e = st["result"]["champion_estimate"]
        if e:
            s.log(f"[auto] done: best team wins {e[0]*100:.1f}% [{e[1]*100:.1f}-{e[2]*100:.1f}] "
                  f"of {e[3]} fresh battles against {len(hw)} hold-out teams")
        st["phase"] = "finished"
        return None

    # -------------------------------------------------------------- report
    def summary(self) -> dict:
        st = self.s.state
        best = st.get("champion") or st.get("incumbent")
        est = weighted_estimate(self.s.records(best), self.w) if best else None
        return {"phase": st.get("phase"), "route": st.get("route", 0), "sweep": st.get("sweep"),
                "slot": st.get("slot"), "champion": best, "champion_estimate": est,
                "battles": self.s.battles_played(), "result": st.get("result")}


def progress(s) -> dict:
    """A user-facing progress description of an auto session."""
    st = s.state
    p = {**PARAMS, **s.params}
    ph = st.get("phase", "init")
    route = int(st.get("route", 0))
    max_routes = int(p["max_routes"])
    if ph == "finished":
        stage, frac = "Done", 1.0
    elif ph == "final":
        stage, frac = "Final check on fresh battles", 0.93
    elif ph == "bring":
        stage, frac = "Choosing what to bring against each opponent", 0.88
    else:
        sweep = int(st.get("sweep", 0))
        slot = int(st.get("slot", 0))
        within = min(0.95, (sweep * 6 + slot) / (6 * 3))
        if route == 0:
            stage = "Improving your team"
            frac = 0.05 + 0.45 * within
        else:
            stage = f"Trying another route ({route + 1} of up to {max_routes})"
            frac = 0.5 + 0.4 * ((route - 1) + within) / max(1, max_routes - 1)
        if ph == "route_duel":
            stage = f"Comparing route {route + 1} with the best team"
    return {"stage": stage, "fraction": round(min(frac, 0.99) if ph != "finished" else 1.0, 3),
            "route": route, "max_routes": max_routes, "sweep": int(st.get("sweep", 0)),
            "slot": int(st.get("slot", 0)), "routes_without_gain": st.get("routes_without_gain", 0),
            "routes_needed_to_stop": int(p["routes_without_gain"])}


def phase_plan(s) -> list[dict]:
    """The stages of a training in order, each done / now / later, for the app."""
    st = s.state
    p = {**PARAMS, **s.params}
    ph = st.get("phase", "init")
    route = int(st.get("route", 0))
    order = ["measure", "improve", "routes", "bring", "final"]
    now = {"init": "measure", "measuring": "measure", "slot_start": "improve", "screen": "improve",
           "challenge": "improve", "done": "improve", "reopen": "improve",
           "route_duel": "routes", "bring": "bring", "final": "final", "finished": None}.get(ph, "improve")
    if now == "improve" and route > 0:
        now = "routes"
    titles = {"measure": "Measure your team", "improve": "Improve one Pokémon at a time",
              "routes": f"Try other routes (up to {int(p['max_routes'])})",
              "bring": "Choose what to bring", "final": "Final check on unseen teams"}
    wants_bring = bool(st.get("bring")) or bool(st.get("bring_plan"))
    if not wants_bring and not p.get("bring_off"):
        try:
            from . import appdata
            pick = int(appdata.format_meta(s.row["format"]).get("pickedTeamSize") or 0)
            wants_bring = 0 < pick < 6
        except Exception:
            pass
    out, seen_now = [], now is None
    for k in order:
        if k == "bring" and not wants_bring and ph != "bring":
            continue
        state = "now" if k == now else ("done" if not seen_now else "later")
        if k == now:
            seen_now = True
        out.append({"key": k, "title": titles[k], "state": state})
    if ph == "finished":
        for o in out:
            o["state"] = "done"
    return out


def species_of_export(text: str) -> list[str]:
    out = []
    for block in (text or "").strip().split("\n\n"):
        first = block.strip().split("\n")[0] if block.strip() else ""
        if not first:
            continue
        name = first.split(" @ ")[0].strip()
        name = re.sub(r"\s*\((M|F)\)\s*$", "", name)
        m = re.search(r"\(([^()]+)\)\s*$", name)
        out.append(m.group(1).strip() if m else name)
    return out


def register():
    sm.MODES["auto"] = AutoMode


# ======================================================================= CLI
def tune_workers(cfg) -> None:
    """Use the machine: separate bot processes on most cores (the app's
    default), unless the user configured something else."""
    import os
    from .config import DEFAULTS
    allowed = int(os.environ.get("POKELAB_CORES") or 0)
    if allowed:                                   # the app's "cores for battles" setting
        cfg.set("batch.workers", max(1, min(16, allowed)))
    elif int(cfg.get("batch.workers") or 0) == int(DEFAULTS["batch"]["workers"]):
        cfg.set("batch.workers", max(2, min(8, (os.cpu_count() or 2) - 1)))
    doubles = False
    try:
        from . import appdata
        doubles = appdata.format_meta(cfg.get("battle_format")).get("gameType") == "doubles"
    except Exception:
        pass
    for seat in ("engines.my_seat", "engines.opp_seat"):
        cur = str(cfg.get(seat) or "")
        if cur == "scripted" or (doubles and cur.split(":")[0].split("@")[0] in ("foulplay", "metamon")):
            cfg.set(seat, "subproc")          # the doubles brain lives in the heuristic bots


def apply_bots(cfg, bots: str) -> None:
    """Battle bots for both seats: fast (default), smart (one turn ahead, singles) or
    mix (smart in half of the battles). Doubles always use the fast pair search."""
    if bots not in ("smart", "mix"):
        return
    for seat in ("engines.my_seat", "engines.opp_seat"):
        cur = str(cfg.get(seat) or "")
        if cur.split(":")[0].split("@")[0] in ("subproc", "scripted") and "brain=" not in cur:
            cfg.set(seat, cur + ("," if "@" in cur else "@") + f"brain={bots}")


def cli_main(cfg, argv: list[str]) -> int:
    """pokelab auto --spec spec.json

    spec: {"format", "sets": [set|null x6], "locks": {slot: "species"|"set"},
           "opponents": {"kind": "meta"} | {"kind": "teams", "keys": [...]},
           "budget_s": seconds|null, "name": str}
    """
    import argparse
    import signal
    ap = argparse.ArgumentParser(prog="pokelab auto")
    ap.add_argument("--spec", required=True)
    a = ap.parse_args(argv)
    spec = json.loads(Path(a.spec).read_text("utf-8"))
    from .cli import _server
    cfg.set("battle_format", spec["format"])
    tune_workers(cfg)
    apply_bots(cfg, spec.get("bots") or "fast")
    srv = _server(cfg)
    try:
        s = start(cfg, spec["format"], spec.get("sets") or [], spec.get("locks"),
                  spec.get("opponents"), budget_s=spec.get("budget_s"),
                  name=spec.get("name") or "", params=spec.get("params"),
                  settings=spec.get("settings"), log=print)
        signal.signal(signal.SIGINT, lambda *_: (print("\nstopping after current battles"),
                                                 s.quit()))
        from . import control
        control.set_handlers(pause=s.pause, resume=s.resume, quit=s.quit)
        control.watch()
        res = s.run()
        print(f"[auto] session {s.id} {res['status']}")
        return 0
    finally:
        if srv:
            srv.stop()


# ============================================================ training settings
# Levels 0..10 the app shows as bars with -/+. Defaults reproduce the plain
# "win rate against the meta" training. Defined once here; the app renders them.
SETTINGS = [
    {"key": "win", "group": "reward", "default": 10, "min": 1, "title": "Winning",
     "info": "Every battle the team wins counts. This is the base of the score.",
     "up": "Winning matters more than the extras below.",
     "down": "The extras below (clean wins, fast wins) weigh relatively more."},
    {"key": "margin", "group": "reward", "default": 0, "title": "Clean wins",
     "info": "How many of your Pokémon are still standing at the end of a battle (and how "
             "many of the opponent's are not). Close losses also count a little in your favour.",
     "up": "Prefers teams that win comfortably and lose narrowly: safer, more forgiving to play.",
     "down": "Only the result counts, however close the battle was."},
    {"key": "speed", "group": "reward", "default": 0, "title": "Fast wins",
     "info": "Winning in fewer turns.",
     "up": "Prefers aggressive teams that end battles quickly (less time for things to go wrong).",
     "down": "No preference: slow, defensive wins count as much as fast ones."},
    {"key": "meta", "group": "reward", "default": 5, "title": "Popular opponents",
     "info": "How much more the most played teams count than the rare ones, when the training "
             "picks opponents and judges a change.",
     "up": "Specialises against the top of the meta (what you will meet most often).",
     "down": "Treats every opponent team alike: broader, but less tuned to what is common."},
    {"key": "robust", "group": "reward", "default": 0, "title": "Hard matchups",
     "info": "Extra weight on the opponents your team does worst against (the bottom 20% of "
             "matchups), so changes that fix bad matchups are preferred.",
     "up": "Fewer auto-losses, possibly a slightly lower average.",
     "down": "Maximises the average win rate, even if a few matchups stay bad."},
    {"key": "certainty", "group": "training", "default": 5, "title": "Certainty",
     "info": "How sure the training must be before it keeps a change (the chance of keeping a "
             "change that only looked better by luck: 25% at the lowest level, 5% by default, "
             "1% at the highest).",
     "up": "Fewer lucky flukes kept, but each decision needs more battles.",
     "down": "Faster progress and more changes kept, but some of them may not really be better."},
    {"key": "sensitivity", "group": "training", "default": 5, "title": "Small improvements",
     "info": "The smallest win-rate gain the training tries to detect: 10 points at the lowest "
             "level, 5 by default, 2.5 at the highest.",
     "up": "Finds small gains a finished training missed. Needs many more battles per decision.",
     "down": "Only big gains count: quick decisions, coarse tuning."},
    {"key": "explore", "group": "training", "default": 5, "title": "Unusual options",
     "info": "How many off-meta options (rarely used moves, items, abilities, spreads, other "
             "Pokémon) are tried on each Pokémon per pass, next to the popular ones.",
     "up": "Explores surprising sets and Pokémon; each pass takes longer.",
     "down": "Sticks to what the meta uses; faster passes."},
    {"key": "patience", "group": "training", "default": 5, "title": "Patience",
     "info": "How many rebuilt teams in a row may end up worse before the training stops "
             "(1 at the lowest level, 2 by default, 5 at the highest).",
     "up": "Keeps looking for a better route for longer.",
     "down": "Stops sooner."},
    {"key": "keep", "group": "training", "default": 0, "title": "Keep my Pokémon",
     "info": "How much better a team must be before a Pokémon from your starting team is "
             "replaced (0 to 10 extra win-rate points).",
     "up": "Your Pokémon stay unless a replacement is clearly better; their sets are still tuned.",
     "down": "Any Pokémon may be replaced as soon as something wins more."},
]
SETTING_DEFAULTS = {s["key"]: s["default"] for s in SETTINGS}


def clean_settings(levels: dict | None) -> dict:
    out = dict(SETTING_DEFAULTS)
    for s in SETTINGS:
        v = (levels or {}).get(s["key"])
        if v is not None:
            out[s["key"]] = int(max(s.get("min", 0), min(10, int(v))))
    return out


def settings_params(levels: dict | None) -> dict:
    """Optimizer parameters for the settings levels."""
    L = clean_settings(levels)
    alpha = 0.25 * (0.04 ** (L["certainty"] / 10))          # 0.25 .. 0.05 (5) .. 0.01
    delta1 = 0.10 * (0.5 ** (L["sensitivity"] / 5))          # 0.10 .. 0.05 (5) .. 0.025
    patience = [1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 5][L["patience"]]
    return {
        "sprt": {"delta0": 0.0, "delta1": round(delta1, 4), "alpha": round(alpha, 4), "beta": 0.2,
                 "max_pairs": int(1500 * max(1.0, 0.05 / delta1) ** 1.5)},
        "explore_neighbours": int(round(L["explore"] * 1.6)),
        "swap_candidates": 2 + L["explore"] // 2,
        "routes_without_gain": patience,
        "max_routes": patience + 2,
        "objective": "mean" if L["robust"] == 0 else "mean-cvar",
        "lambda": L["robust"] / 10,
        "cvar_alpha": 0.2,
        "keep_margin": L["keep"] / 100,
        "meta_alpha": L["meta"] / 5,
        "reward": {"win": L["win"] / 10, "margin": L["margin"] / 20, "speed": L["speed"] / 20},
        "settings": L,
    }


def battle_reward(won, turns, my_left, opp_left, rw: dict, size: int, doubles: bool) -> float:
    """One battle's score in [0, 1]. With only 'win' weighted it is just the result."""
    won = 1.0 if won else 0.0
    w, m, sp = rw.get("win", 1.0), rw.get("margin", 0.0), rw.get("speed", 0.0)
    if not m and not sp:
        return won
    margin = ((my_left or 0) - (opp_left or 0) + size) / (2 * size)
    horizon = 20 if doubles else 40
    fast = won * max(0.0, 1 - (turns or horizon) / horizon)
    return (w * won + m * margin + sp * fast) / (w + m + sp)
