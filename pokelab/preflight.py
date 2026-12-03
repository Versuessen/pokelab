"""Preflight: find every problem BEFORE a run starts, and self-heal what we can.

Design rule learned the hard way: do not hardcode assumptions about external
projects. Probe them. foul-play's team directory, its team-argument form, and
amago's Python-version quirks all differ between installs, so we detect them
empirically and cache the answer instead of guessing.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Problem:
    where: str
    what: str
    fix: str
    fatal: bool = True

    def __str__(self) -> str:
        s = f"[{'FATAL' if self.fatal else 'warn '}] {self.where}: {self.what}"
        if self.fix:
            s += f"\n         -> {self.fix}"
        return s


# ---------------------------------------------------------------- foul-play
FP_TEAM_DIR_CANDIDATES = ["fp/teams/teams", "teams/teams", "fp/teams", "teams"]


def find_foulplay_team_dir(fp_root: Path) -> Path | None:
    """Locate the directory foul-play actually reads teams from.

    Prefer a candidate that already holds team files; that is the strongest
    evidence it is the real one.
    """
    scored: list[tuple[int, Path]] = []
    for rel in FP_TEAM_DIR_CANDIDATES:
        d = fp_root / rel
        if not d.is_dir():
            continue
        n = len(list(d.rglob("*.txt")))
        scored.append((n, d))
    if not scored:
        return None
    scored.sort(key=lambda t: -t[0])
    return scored[0][1]


def probe_foulplay_team_arg(fp_python: str, fp_root: Path, battle_format: str,
                            log=print) -> tuple[str, str] | None:
    """Work out what --team-name must look like on THIS install.

    Returns (team_dir, name_template) where name_template contains {stem}.
    Tries each candidate directory and each naming form by calling foul-play's
    own load_team(), which is the only authority that matters.
    """
    probe_team = (
        "Great Tusk @ Leftovers\nAbility: Protosynthesis\n"
        "EVs: 252 HP / 252 Atk\nAdamant Nature\n- Earthquake\n"
    )
    stem = "pokelab_probe"

    candidates: list[tuple[Path, str]] = []
    for rel in FP_TEAM_DIR_CANDIDATES:
        d = fp_root / rel
        candidates.append((d, "{fmt}/{stem}.txt"))
        candidates.append((d, "{fmt}/{stem}"))
        candidates.append((d, "{stem}.txt"))
        candidates.append((d, "{stem}"))

    for d, tmpl in candidates:
        try:
            target_rel = tmpl.format(fmt=battle_format, stem=stem)
            path = d / (target_rel if target_rel.endswith(".txt") else target_rel + ".txt")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(probe_team, encoding="utf-8")
        except Exception:
            continue

        code = (
            "import sys\n"
            "from fp.teams.load_team import load_team\n"
            f"load_team({target_rel!r})\n"
            "print('LOADOK')\n"
        )
        try:
            r = subprocess.run([fp_python, "-c", code], cwd=str(fp_root),
                               capture_output=True, text=True, timeout=90)
        except Exception:
            continue
        if "LOADOK" in (r.stdout or ""):
            log(f"foul-play team arg resolved: dir={d} form='{tmpl}'")
            return str(d), tmpl

    # Absolute paths sometimes work when relative forms do not.
    tmp = Path(tempfile.gettempdir()) / f"{stem}.txt"
    tmp.write_text(probe_team, encoding="utf-8")
    code = (
        "from fp.teams.load_team import load_team\n"
        f"load_team({str(tmp)!r})\nprint('LOADOK')\n"
    )
    try:
        r = subprocess.run([fp_python, "-c", code], cwd=str(fp_root),
                           capture_output=True, text=True, timeout=90)
        if "LOADOK" in (r.stdout or ""):
            log("foul-play accepts ABSOLUTE team paths")
            return str(Path(tempfile.gettempdir())), "__ABS__"
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- the sweep
def check_run(cfg, log=print, repair: bool = True, extra_policies=None) -> list[Problem]:
    """Everything that must be true before a batch can start."""
    from . import teams as teamlib
    from .engines import interpreter_can_import, venv_python
    from .server import find_node, find_npm, port_open

    problems: list[Problem] = []
    fmt = cfg["battle_format"]

    # -- my team ---------------------------------------------------------
    mine_cfg = (cfg.get("teams.mine") or "").strip()
    mine = cfg.path_of("teams.mine")
    if not mine_cfg:
        problems.append(Problem(
            "your team", "no team selected",
            "Teams tab -> paste your export -> Save as my team"))
    elif not mine.is_file():
        problems.append(Problem(
            "your team", f"not a file: {mine}",
            "Re-save it from the Teams tab"))
    else:
        try:
            t = teamlib.load_team(mine, "mine")
            ok, msg = teamlib.validate(t, fmt, cfg.path_of("server.ps_root"))
            if not ok:
                problems.append(Problem("your team", f"invalid for {fmt}: {msg[:120]}",
                                        "Fix the team, then Validate all"))
        except Exception as exc:
            problems.append(Problem("your team", f"cannot read: {exc}", ""))

    # -- opponents -------------------------------------------------------
    meta_dir = cfg.path_of("teams.meta_dir")
    metas = teamlib.load_dir(meta_dir, "meta")
    if not metas:
        problems.append(Problem(
            "opponents", f"no .txt teams in {meta_dir}",
            "Add team files there, or use 'Generate from usage stats'"))
    else:
        for t in metas:
            ok, msg = teamlib.validate(t, fmt, cfg.path_of("server.ps_root"))
            if not ok:
                problems.append(Problem(f"opponent {t.path.stem}",
                                        f"invalid: {msg[:100]}", "Fix or remove it"))

    # -- server ----------------------------------------------------------
    if not find_node(cfg.get("server.node_bin", "")):
        problems.append(Problem("server", "Node.js not found",
                                "bash setup/fix-node-path.sh"))
    if not find_npm():
        problems.append(Problem("server", "Linux npm not found",
                                "bash setup/fix-npm.sh", fatal=False))
    if not port_open(cfg.get("server.host"), int(cfg.get("server.port"))):
        problems.append(Problem("server", "not running",
                                "Press Start server (or enable auto-start)",
                                fatal=False))

    # -- engines ---------------------------------------------------------
    from .engines import (IMPORT_PROBE, EngineError, foulplay_required_feature,
                          metamon_gen_tier, parse_policy)
    seats = [(seat, cfg.get(f"engines.{seat}")) for seat in ("my_seat", "opp_seat")]
    seats += [(f"pool {name}", pol) for name, pol in (extra_policies or [])]
    seen = set()
    for seat, text in seats:
        try:
            eng = parse_policy(text).engine
        except EngineError as e:
            problems.append(Problem(seat, str(e), "engine[:agent][@key=value,...]"))
            continue
        if eng in seen:
            continue
        seen.add(eng)
        if eng not in IMPORT_PROBE:          # scripted / subproc: poke-env only
            continue
        root = cfg.path_of(f"engines.{eng}.root")
        py = venv_python(cfg.get(f"engines.{eng}.python"))
        if eng == "foulplay":
            from .engines import foulplay_python
            py = foulplay_python(cfg, fmt)
        if not root.is_dir():
            problems.append(Problem(f"{eng} ({seat})", f"not installed at {root}",
                                    "bash setup/setup.sh --engines core," + eng))
            continue
        if not cfg.get(f"engines.{eng}.python") or not Path(py).exists():
            problems.append(Problem(f"{eng} ({seat})", f"interpreter missing: {py}",
                                    "bash setup/fix-engines.sh"))
            continue

        mod = IMPORT_PROBE[eng]
        ok, why = interpreter_can_import(py, mod, cwd=root)
        if not ok:
            problems.append(Problem(f"{eng} ({seat})", f"cannot import {mod}: {why}",
                                    "bash setup/fix-engines.sh"))
            continue

        if eng == "metamon":
            from .engines import metamon_agent_format
            mapped = metamon_agent_format(fmt, bool(cfg.get("engines.metamon.allow_proxy_formats", True)))
            if mapped is None:
                problems.append(Problem("metamon", f"Metamon cannot play {fmt}",
                                        "Metamon plays gen1-9 OU/UU/NU/Ubers (+ Champions via gen9ou)"))
            elif mapped[1]:
                problems.append(Problem("metamon", f"{fmt} is played by a {mapped[0]} policy "
                                        "(out of distribution; Megas added automatically)",
                                        "", fatal=False))
            r = subprocess.run([py, "-c", "import sys; print(sys.version_info[:2] < (3, 12))"],
                               capture_output=True, text=True, timeout=30)
            if r.stdout.strip() == "False":
                problems.append(Problem(
                    "metamon", "its venv runs Python 3.12+; amago crashes there "
                    "(random.randint on a float, removed in 3.12)",
                    "Recreate it with Python 3.11: bash setup/fix-engines.sh --metamon"))

        if eng == "foulplay":
            from .engines import foulplay_build
            need = foulplay_required_feature(fmt)
            py, built_with = foulplay_build(cfg, fmt)
            if not built_with:
                problems.append(Problem(
                    "foulplay", f"unknown poke-engine build feature (needs '{need}' for {fmt})",
                    "Re-run setup, or set engines.foulplay.engine_feature if you built "
                    "it yourself", fatal=False))
            elif built_with != need:
                problems.append(Problem(
                    "foulplay", f"poke-engine was built for '{built_with}' but {fmt} "
                    f"needs '{need}'. A mismatched build plays silently wrong.",
                    f"bash setup/install-engines.sh --engines foulplay --foulplay-feature {need}"))
            cached_dir = cfg.get("engines.foulplay.team_root") or ""
            cached_tmpl = cfg.get("engines.foulplay.team_arg_form") or ""
            if not (cached_dir and cached_tmpl and Path(cached_dir).is_dir()):
                res = probe_foulplay_team_arg(py, root, fmt, log=log)
                if res is None:
                    problems.append(Problem(
                        "foulplay", "could not work out how it loads teams",
                        f"Check {root}/fp/teams/load_team.py and set "
                        "engines.foulplay.team_root manually"))
                else:
                    cfg.set("engines.foulplay.team_root", res[0])
                    cfg.set("engines.foulplay.team_arg_form", res[1])
                    cfg.save()

    return problems


def report(problems: list[Problem], log=print) -> bool:
    """Log the findings. Returns True when it is safe to run."""
    if not problems:
        log("preflight: all checks passed")
        return True
    fatal = [p for p in problems if p.fatal]
    for p in problems:
        for line in str(p).split("\n"):
            log(line)
    if fatal:
        log(f"preflight: {len(fatal)} blocking problem(s) — run not started")
        return False
    log(f"preflight: {len(problems)} warning(s), continuing")
    return True
