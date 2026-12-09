"""Smogon `chaos` usage statistics: download, cache, and read as probabilities.

Facts about the chaos JSON this module relies on (checked against
gen9ou-1695 for 2026-11, 568,176 battles):

* `usage` is P(species is on a team); it sums to 6 over all species.
* The weighted count of species A is sum(A["Abilities"].values()).
* `Teammates[B] / count(A)` is P(B on team | A on team).
* `Moves[m] / count(A)` is P(m in A's moveset); moves sum to 4 * count(A).
* Items/Abilities/Tera Types/Spreads sum to count(A).
* Keys of items/moves/abilities/tera types are Showdown ids
  ("heavydutyboots"); spreads are "Nature:hp/atk/def/spa/spd/spe".

The rating cutoff picks whose battles count most. PokeLab defaults to 1500
because the target is the 1500-1800 ladder (master prompt §10.2); 1695 is
Smogon's "OU standard" and skews to stronger players. Cutoff and month are
stored with every field built from the data.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://www.smogon.com/stats"
MISS_TTL_S = 6 * 3600     # formats without stats are checked again after this
UA = {"User-Agent": "PokeLab/2 (local team research tool; +https://github.com/smogon)"}


def _get(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def available(fmt: str, months_back: int = 6) -> list[tuple[str, int]]:
    """[(month, cutoff), ...] that exist for a format, newest month first."""
    out: list[tuple[str, int]] = []
    y, m = date.today().year, date.today().month
    for _ in range(months_back):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        ym = f"{y:04d}-{m:02d}"
        try:
            html = _get(f"{BASE}/{ym}/chaos/", timeout=30).decode("utf-8", "replace")
        except Exception:
            continue
        for c in sorted({int(x) for x in re.findall(rf'"{re.escape(fmt)}-(\d+)\.json"', html)}):
            out.append((ym, c))
        if out:
            break
    return out


def pick_cutoff(cutoffs: list[int], wanted: int) -> int:
    """The available cutoff closest to the wanted one (ties: the lower)."""
    return min(cutoffs, key=lambda c: (abs(c - wanted), c))


@dataclass
class UsageStats:
    format: str
    month: str
    cutoff: int
    battles: int
    data: dict = field(repr=False)

    # ---------------------------------------------------------------- basics
    @property
    def species(self) -> list[str]:
        return sorted(self.data, key=lambda s: -self.data[s].get("usage", 0))

    def usage(self, sp: str) -> float:
        return float(self.data.get(sp, {}).get("usage", 0.0))

    def count(self, sp: str) -> float:
        d = self.data.get(sp) or {}
        return float(sum((d.get("Abilities") or {}).values())) or 1e-9

    def teammate(self, a: str, b: str) -> float:
        """P(b on team | a on team)."""
        d = self.data.get(a) or {}
        return float((d.get("Teammates") or {}).get(b, 0.0)) / self.count(a)

    def dist(self, sp: str, key: str) -> dict[str, float]:
        """A per-species distribution normalised to probabilities.

        For Moves the values are P(move in moveset) (sum = 4).
        """
        d = (self.data.get(sp) or {}).get(key) or {}
        c = self.count(sp)
        return {k: float(v) / c for k, v in d.items() if k and v > 0}

    def checks(self, sp: str) -> dict[str, dict]:
        """`Checks and Counters`: {mon: {n, p, d}} (p = KO/switch-out score)."""
        return dict((self.data.get(sp) or {}).get("Checks and Counters") or {})

    @property
    def key(self) -> str:
        return f"{self.format}-{self.cutoff}@{self.month}"


def load(fmt: str, cutoff: int = 1500, month: str | None = None,
         cache_dir: Path | None = None, log=print) -> UsageStats:
    """Cached chaos stats. Picks the newest month and the closest cutoff."""
    cache_dir = Path(cache_dir or ROOT / "data" / "usage")
    if month is None:
        miss = cache_dir / f"missing-{fmt}"
        if miss.exists() and time.time() - miss.stat().st_mtime < MISS_TTL_S and \
                not sorted(cache_dir.glob(f"*/{fmt}-*.json")):
            raise RuntimeError(f"no Smogon usage stats found for {fmt} (checked recently)")
        avail = available(fmt)
        if not avail:
            try:
                miss.parent.mkdir(parents=True, exist_ok=True)
                miss.write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            except OSError:
                pass
            # offline: newest cached file for the format
            cached = sorted(cache_dir.glob(f"*/{fmt}-*.json"), reverse=True)
            if not cached:
                raise RuntimeError(f"no Smogon usage stats found for {fmt} "
                                   "(online or cached)")
            p = cached[0]
            month, c = p.parent.name, int(p.stem.rsplit("-", 1)[1])
            log(f"[usage] offline: using cached {month} {fmt}-{c}")
            return _from_file(fmt, month, c, p)
        month = avail[0][0]
        cutoff = pick_cutoff([c for m, c in avail if m == month], cutoff)
    out = cache_dir / month / f"{fmt}-{cutoff}.json"
    if not out.exists():
        url = f"{BASE}/{month}/chaos/{fmt}-{cutoff}.json"
        log(f"[usage] fetching {url}")
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = _get(url, timeout=300)
        json.loads(raw)                  # fail before caching a broken file
        out.write_bytes(raw)
    return _from_file(fmt, month, cutoff, out)


def _from_file(fmt: str, month: str, cutoff: int, path: Path) -> UsageStats:
    d = json.loads(Path(path).read_text())
    info = d.get("info", {})
    return UsageStats(format=fmt, month=month, cutoff=cutoff,
                      battles=int(info.get("number of battles", 0)), data=d.get("data", {}))


def parse_spread(spread: str) -> tuple[str, dict[str, int]]:
    """'Jolly:0/252/0/0/4/252' -> ('Jolly', {'hp': 0, 'atk': 252, ...})."""
    nature, _, evs = spread.partition(":")
    keys = ("hp", "atk", "def", "spa", "spd", "spe")
    try:
        vals = [int(x) for x in evs.split("/")]
    except ValueError:
        vals = [0] * 6
    return nature or "Serious", dict(zip(keys, (vals + [0] * 6)[:6]))


# ---------------------------------------------------------------- pkmn teams
PKMN_TEAMS = "https://data.pkmn.cc/teams/{fmt}.json"


def fetch_sample_teams(fmt: str, cache_dir: Path | None = None, max_age_h: float = 24,
                       log=print) -> tuple[list[dict], str]:
    """Validated sample teams from the pkmn teams API, cached for a day.

    Returns (teams, fetched_at). Each team: {name, author, data: [sets...]}.
    The API aggregates the sample-team threads linked from Showdown's
    config/formats.ts plus Smogon's RoA, and re-validates them daily.
    """
    cache_dir = Path(cache_dir or ROOT / "data" / "cache")
    p = cache_dir / f"pkmn_{fmt}.json"
    if p.exists() and time.time() - p.stat().st_mtime < max_age_h * 3600:
        return json.loads(p.read_text()), _mtime(p)
    try:
        raw = _get(PKMN_TEAMS.format(fmt=fmt), timeout=60)
        teams = json.loads(raw)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        return teams, _mtime(p)
    except Exception as exc:
        if p.exists():
            log(f"[teams] pkmn API unreachable ({exc}); using cached copy")
            return json.loads(p.read_text()), _mtime(p)
        if "404" in str(exc):
            return [], ""
        raise


def _mtime(p: Path) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(p.stat().st_mtime))


DIST_KEYS = ("Abilities", "Items", "Moves", "Tera Types", "Teammates")


def blend(smogon: UsageStats, library: UsageStats, w_smogon: float) -> UsageStats:
    """One UsageStats from Smogon's monthly statistics and the replay library.

    Each species' usage and each distribution (abilities, items, moves, Tera
    types, teammates) is a mixture: w_smogon of Smogon's, the rest from the
    library; a species only one source knows keeps that source's numbers.
    Spreads and checks come from Smogon (replays do not show them)."""
    out = {}
    w = max(0.0, min(1.0, float(w_smogon)))
    for sp in set(smogon.data) | set(library.data):
        in_s, in_l = sp in smogon.data, sp in library.data
        ws = w if (in_s and in_l) else (1.0 if in_s else 0.0)
        d = {"usage": ws * smogon.usage(sp) + (1 - ws) * library.usage(sp)}
        for key in DIST_KEYS:
            ds = smogon.dist(sp, key) if in_s else {}
            dl = library.dist(sp, key) if in_l else {}
            ks, kl = (ws if ds else 0.0), ((1 - ws) if dl else 0.0)
            tot = ks + kl or 1.0
            mix = {k: (ks * ds.get(k, 0.0) + kl * dl.get(k, 0.0)) / tot for k in set(ds) | set(dl)}
            d[key] = {k: v * 1000.0 for k, v in mix.items() if v > 0}
        if not d["Abilities"]:
            d["Abilities"] = {"__unknown__": 1000.0}
        src = smogon.data.get(sp) or {}
        d["Spreads"] = dict(src.get("Spreads") or {})
        d["Checks and Counters"] = dict(src.get("Checks and Counters") or {})
        out[sp] = d
    return UsageStats(format=smogon.format, month=f"{smogon.month}+library", cutoff=smogon.cutoff,
                      battles=smogon.battles + library.battles, data=out)


def smogon_weight(month: str, today: str | None = None) -> float:
    """How much Smogon's month counts next to fresh replays: 0.6 for last month's
    statistics, less as they age (a new regulation makes old months misleading)."""
    try:
        y, m = (int(x) for x in month.split("-")[:2])
        ty, tm = (int(x) for x in (today or time.strftime("%Y-%m")).split("-")[:2])
        age = (ty - y) * 12 + (tm - m)
    except ValueError:
        return 0.5
    return max(0.2, min(0.6, 0.6 - 0.1 * max(0, age - 1)))
