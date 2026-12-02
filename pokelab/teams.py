"""Team import, normalization, packing, validation, content-hash versioning."""
from __future__ import annotations

import hashlib
import re
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

GENS = ["gen1", "gen2", "gen3", "gen4", "gen5", "gen6", "gen7", "gen8", "gen9"]
# Offline fallback only. The live list comes from the server itself
# (showdown.list_formats); v13's hardcoded list went stale (it still offered
# gen9vgc2026regi, a doubles format that no longer exists on Showdown).
COMMON_FORMATS = [
    "gen9ou", "gen9ubers", "gen9uu", "gen9championsou",
    "gen8ou", "gen7ou", "gen6ou", "gen5ou", "gen4ou", "gen3ou", "gen2ou", "gen1ou",
]


@dataclass(frozen=True)
class Team:
    name: str
    path: Path
    export: str
    packed: str
    team_id: str
    species: tuple[str, ...]

    @property
    def label(self) -> str:
        return f"{self.name}@{self.team_id}"


def normalize_export(text: str) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").split("\n")]
    # Strip '#' metadata the teams browser writes; Showdown exports have no
    # comments, so a leading-# line is always ours and must not become a mon.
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


def species_of(export: str) -> tuple[str, ...]:
    out = []
    for block in export.strip().split("\n\n"):
        if not block.strip():
            continue
        head = block.split("\n", 1)[0].split("@")[0].strip()
        head = re.sub(r"\s*\((M|F)\)$", "", head).strip()
        m = re.match(r"^.*?\((.+)\)$", head)
        out.append((m.group(1) if m else head).strip())
    return tuple(out)


def pack(export: str) -> str:
    """Packed format. Uses poke-env when available, else a local packer."""
    try:
        from poke_env.teambuilder import ConstantTeambuilder
        return ConstantTeambuilder(export).yield_team()
    except Exception:
        return _pack_fallback(export)


def _pack_fallback(export: str) -> str:
    """Minimal Showdown packer, used if poke-env isn't installed yet."""
    def ident(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", s.lower())

    packed = []
    for block in export.strip().split("\n\n"):
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        if not lines:
            continue
        head = lines[0]
        item = ""
        if "@" in head:
            head, item = head.split("@", 1)
        head, item = head.strip(), ident(item)
        # Strip the gender marker BEFORE nickname extraction, or "(M)" gets
        # captured as part of the species name.
        gender = ""
        gm = re.search(r"\((M|F)\)\s*$", head)
        if gm:
            gender = gm.group(1)
            head = head[:gm.start()].strip()
        nick, species = "", head
        m = re.match(r"^(.*?)\s*\((.+?)\)\s*$", head)
        if m:
            nick, species = m.group(1).strip(), m.group(2).strip()

        ability = level = shiny = happiness = nature = tera = ""
        evs = ivs = ""
        moves = []
        for ln in lines[1:]:
            low = ln.lower()
            if low.startswith("ability:"):
                ability = ident(ln.split(":", 1)[1])
            elif low.startswith("level:"):
                level = ln.split(":", 1)[1].strip()
            elif low.startswith("shiny:"):
                shiny = "S" if "yes" in low else ""
            elif low.startswith("happiness:"):
                happiness = ln.split(":", 1)[1].strip()
            elif low.startswith("tera type:"):
                tera = ln.split(":", 1)[1].strip()
            elif low.startswith("evs:"):
                evs = _stats(ln.split(":", 1)[1], "0")
            elif low.startswith("ivs:"):
                ivs = _stats(ln.split(":", 1)[1], "")
            elif low.endswith("nature"):
                nature = ln.rsplit(" ", 1)[0].strip()
            elif ln.startswith("-"):
                moves.append(ident(ln[1:]))
        # Showdown packed format: NAME|SPECIES|... where SPECIES is left blank
        # when it equals NAME. With no nickname, NAME carries the species.
        name_field = nick or species
        species_field = ident(species) if nick else ""
        # The final packed field is itself comma-separated:
        # HAPPINESS,POKEBALL,HIDDENPOWERTYPE,GIGANTAMAX,DYNAMAXLEVEL,TERATYPE.
        # v13 wrote these as extra '|' fields, which silently dropped Tera.
        tail = happiness
        if tera:
            tail = ",".join([happiness, "", "", "", "", tera])
        packed.append("|".join([
            name_field, species_field, item, ability, ",".join(moves),
            nature, evs, gender, ivs, shiny, level, tail,
        ]))
    return "]".join(packed)


def _stats(text: str, default: str) -> str:
    order = ["hp", "atk", "def", "spa", "spd", "spe"]
    vals = {k: default for k in order}
    for part in text.split("/"):
        part = part.strip()
        if not part:
            continue
        bits = part.split()
        if len(bits) >= 2:
            vals[bits[1].lower()] = bits[0]
    return "" if all(v == default for v in vals.values()) else ",".join(vals[k] for k in order)


def load_team(path: str | Path, name: str | None = None) -> Team:
    path = Path(path)
    export = normalize_export(path.read_text(encoding="utf-8"))
    return Team(name=name or path.stem, path=path, export=export, packed=pack(export),
                team_id=hashlib.sha256(export.encode()).hexdigest()[:12],
                species=species_of(export))


def team_from_text(text: str, name: str, dest: Path) -> Team:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(normalize_export(text), encoding="utf-8")
    return load_team(dest, name)


def fetch_pokepaste(url: str) -> str:
    """Accepts a pokepast.es URL (with or without /raw) and returns the export text."""
    url = url.strip().rstrip("/")
    if "pokepast.es" in url and not url.endswith("/raw"):
        url += "/raw"
    req = urllib.request.Request(url, headers={"User-Agent": "pokelab/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def load_dir(directory: str | Path, prefix: str = "meta") -> list[Team]:
    d = Path(directory)
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.txt")):
        try:
            out.append(load_team(p, name=f"{prefix}/{p.stem}"))
        except Exception:
            continue
    return out


_VALIDATION_CACHE: dict[tuple[str, str, str], tuple[bool, str]] = {}


def validate(team: Team, battle_format: str, ps_root: Path) -> tuple[bool, str]:
    """Validate against real server rules via the PS CLI (authoritative).

    Cached per (team content, format, Showdown commit) within the process:
    v13 re-spawned node for every meta team on every optimizer evaluation.
    """
    ps_root = Path(ps_root)
    if not (ps_root / "pokemon-showdown").exists():
        return True, "SKIPPED (pokemon-showdown not installed)"
    from .showdown import commit
    key = (team.team_id, battle_format, commit(ps_root))
    if key in _VALIDATION_CACHE:
        return _VALIDATION_CACHE[key]
    res = _validate_uncached(team, battle_format, ps_root)
    if not res[1].startswith("SKIPPED"):
        _VALIDATION_CACHE[key] = res
    return res


def _validate_uncached(team: Team, battle_format: str, ps_root: Path) -> tuple[bool, str]:
    from .server import find_node
    node = find_node() or "node"
    try:
        proc = subprocess.run(
            [node, "pokemon-showdown", "validate-team", battle_format],
            cwd=str(ps_root), input=team.packed, capture_output=True, text=True,
            timeout=60,
        )
    except FileNotFoundError:
        return True, "SKIPPED (node not found)"
    except subprocess.TimeoutExpired:
        return False, "validator timed out"
    ok = proc.returncode == 0
    return ok, (proc.stderr or proc.stdout).strip() or ("valid" if ok else "invalid")


def gen_of(battle_format: str) -> str:
    m = re.match(r"(gen\d+)", battle_format.lower())
    return m.group(1) if m else "gen9"


def available_formats(cfg) -> list[str]:
    """Singles formats from the installed server, falling back to a short list."""
    try:
        from .showdown import list_formats
        ids = [f["id"] for f in list_formats(cfg)]
        return ids or list(COMMON_FORMATS)
    except Exception:
        return list(COMMON_FORMATS)


def mechanic_warning(battle_format: str, cfg=None, engines: list[str] | None = None) -> str:
    """One-line summary of capability warnings (see capabilities.run_warnings).

    Kept for the UI/report call sites. Without a config it cannot ask the
    simulator, so it says nothing rather than guess from the gen number.
    """
    if cfg is None:
        return ""
    try:
        from . import db
        from .capabilities import run_warnings
        from .config import Config
        import copy
        c = Config(copy.deepcopy(cfg.raw), None)
        c.set("battle_format", battle_format)
        con = db.connect(cfg.path_of("storage.db"))
        engines = engines or [cfg.get("engines.my_seat"), cfg.get("engines.opp_seat")]
        return " ".join(run_warnings(c, con, engines))
    except Exception as exc:
        return f"capability check failed: {exc}"
