"""Seat adapters. Each side of a battle is driven by one Seat.

  scripted  - poke-env heuristic, in-process (always available, fastest to start)
  subproc   - the same poke-env heuristic in its own process (uses more cores;
              also the reference "external engine" for tests)
  foulplay  - MCTS over poke-engine (own venv, GPL-3.0, kept a separate process)
  metamon   - learned policies trained on human replays + self-play (own venv)

Every seat speaks the same tiny contract (start/alive/finished_ok/stop) and
plays by challenge on the local server: the opponent seat is started first as
the *acceptor*, the runner waits until it is visibly online, then starts my
seat as the *challenger*. Any combination of engines works the same way; v13
only special-cased scripted-vs-scripted and silently hung on mixed seats.

Subprocess engines vendor incompatible poke-env versions, so they never share
PokeLab's interpreter.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .server import _popen_kwargs, terminate

ROOT = Path(__file__).resolve().parent.parent
SHIMS = Path(__file__).resolve().parent / "engine_shims"

ENGINE_INFO = {
    "scripted": {
        "label": "Scripted (poke-env heuristic, in-process)",
        "note": "Always available. Rule-based, not humanlike. Plumbing, screening, calibration.",
        "needs_subprocess": False,
    },
    "subproc": {
        "label": "Scripted (poke-env heuristic, own process)",
        "note": "Same policy as scripted, one process per seat: uses more CPU cores.",
        "needs_subprocess": True,
    },
    "foulplay": {
        "label": "foul-play (MCTS search)",
        "note": "Tactically strong, slow, plays like a computer. Stress tests / ceiling.",
        "needs_subprocess": True,
    },
    "metamon": {
        "label": "Metamon (learned from human replays)",
        "note": "Transformer policies trained on human ladder replays + self-play. "
                "The humanlike seat. Needs its own Python 3.10/3.11 venv.",
        "needs_subprocess": True,
    },
}

# What each engine's import probe is (module importable in its own venv).
IMPORT_PROBE = {"foulplay": "fp", "metamon": "metamon"}


def venv_python(configured: str | None) -> str:
    """Absolute path to an interpreter WITHOUT resolving symlinks.

    A venv's bin/python is a symlink to the base interpreter. Path.resolve()
    follows it, so you end up running the base interpreter and the venv's
    site-packages vanish.
    """
    p = (configured or "").strip()
    if not p:
        return sys.executable
    return os.path.abspath(os.path.expanduser(p))


def interpreter_can_import(python: str, module: str, cwd: Path | None = None,
                           timeout: int = 120) -> tuple[bool, str]:
    try:
        r = subprocess.run([python, "-c", f"import {module}"],
                           capture_output=True, text=True, timeout=timeout,
                           cwd=str(cwd) if cwd else None)
        if r.returncode == 0:
            return True, "ok"
        lines = (r.stderr or r.stdout).strip().splitlines() or ["(no output)"]
        return False, lines[-1][:200]
    except Exception as exc:
        return False, str(exc)[:200]


def proc_tree_rss_mb(pid: int) -> float | None:
    """Resident memory of a process and all its descendants (Linux /proc)."""
    if not Path("/proc").exists():
        return None
    total, stack, seen = 0, [pid], set()
    while stack:
        p = stack.pop()
        if p in seen:
            continue
        seen.add(p)
        try:
            for line in Path(f"/proc/{p}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1])
                    break
            for task in Path(f"/proc/{p}/task").iterdir():
                kids = (task / "children").read_text().split()
                stack.extend(int(k) for k in kids)
        except (OSError, ValueError):
            continue
    return total / 1024.0


@dataclass(frozen=True)
class Policy:
    """Who plays a seat: engine plus per-seat overrides.

    Text form (stored verbatim with every battle):
        engine[:agent][@key=value,key=value]
    e.g. scripted, scripted:heuristic_stock, foulplay@search_time_ms=500,
         metamon:Abra, metamon:Kakuna@temperature=0.8
    Keys override engines.<engine>.<key> from config for this seat only."""
    engine: str
    agent: str = ""
    params: tuple = ()

    def get(self, key: str, default=None):
        for k, v in self.params:
            if k == key:
                return v
        return default

    def __str__(self) -> str:
        out = self.engine + (f":{self.agent}" if self.agent else "")
        if self.params:
            out += "@" + ",".join(f"{k}={v}" for k, v in self.params)
        return out


def _coerce(v: str):
    lv = v.lower()
    if lv in ("true", "false"):
        return lv == "true"
    try:
        return int(v)
    except ValueError:
        pass
    try:
        return float(v)
    except ValueError:
        return v


def parse_policy(text) -> Policy:
    if isinstance(text, Policy):
        return text
    s = str(text or "").strip()
    if not s:
        raise EngineError("empty seat policy")
    params: tuple = ()
    if "@" in s:
        s, rest = s.split("@", 1)
        kv = []
        for part in rest.split(","):
            if not part.strip():
                continue
            if "=" not in part:
                raise EngineError(f"policy parameter {part!r} needs key=value")
            k, v = part.split("=", 1)
            kv.append((k.strip(), _coerce(v.strip())))
        params = tuple(sorted(kv))
    engine, _, agent = s.partition(":")
    engine = engine.strip()
    if engine not in SEAT_CLASSES:
        raise EngineError(f"unknown engine {engine!r} in policy {text!r} "
                          f"(known: {', '.join(SEAT_CLASSES)})")
    return Policy(engine, agent.strip(), params)


@dataclass
class SeatSpec:
    username: str
    team_export: str
    battle_format: str
    run_count: int
    role: str                 # "challenger" | "acceptor"
    opponent: str             # the other seat's username (both roles need it)
    policy: Policy | None = None


class EngineError(RuntimeError):
    pass


class Seat:
    """Contract shared by in-process and subprocess seats."""

    def opt(self, key: str, default=None):
        """Per-seat policy override, else engines.<engine>.<key>, else default."""
        p = getattr(self.spec, "policy", None)
        if p is not None:
            v = p.get(key)
            if v is not None:
                return v
        v = self.cfg.get(f"engines.{self.engine}.{key}")
        return default if v in (None, "") else v

    engine = "?"

    def __init__(self, cfg, spec: SeatSpec, log_dir: Path, log=print):
        self.cfg, self.spec, self.log = cfg, spec, log
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def start(self) -> None: ...
    def alive(self) -> bool: ...
    def finished_ok(self) -> bool: ...
    def failure(self) -> str: return ""
    def stop(self) -> None: ...
    def rss_mb(self) -> float | None: return None
    def own_results(self) -> list[int]:
        """Win(1)/loss(0) per battle from the seat's OWN point of view.

        Fallback only, for servers that are not writing battle logs.
        """
        return []

    @property
    def ready_timeout(self) -> float:
        return float(self.cfg.get(f"engines.{self.engine}.ready_timeout_s", 120))


# ----------------------------------------------------------------- in-process
class ScriptedSeat(Seat):
    """poke-env player running on poke-env's shared background event loop."""

    engine = "scripted"

    def __init__(self, cfg, spec, log_dir, log=print):
        super().__init__(cfg, spec, log_dir, log)
        self.player = None
        self.future = None

    def start(self) -> None:
        from poke_env import AccountConfiguration, ServerConfiguration
        from poke_env.concurrency import POKE_LOOP
        from poke_env.player import (MaxBasePowerPlayer, RandomPlayer,
                                     SimpleHeuristicsPlayer)

        from .engine_shims.heuristic_player import GimmickHeuristicsPlayer
        pol = self.spec.policy
        kind = (pol.agent if pol and pol.agent else None) or self.opt("kind", "heuristic")
        # "heuristic" = the gimmick-aware version; "heuristic_stock" keeps
        # poke-env's original (no Tera/Mega/Z) for comparisons.
        cls = {"random": RandomPlayer, "maxbp": MaxBasePowerPlayer,
               "heuristic": GimmickHeuristicsPlayer,
               "heuristic_stock": SimpleHeuristicsPlayer}.get(kind, GimmickHeuristicsPlayer)
        server = ServerConfiguration(self.cfg.websocket,
                                     "https://play.pokemonshowdown.com/action.php?")
        self.player = cls(
            account_configuration=AccountConfiguration(self.spec.username, None),
            server_configuration=server, battle_format=self.spec.battle_format,
            team=self.spec.team_export, max_concurrent_battles=1,
            start_timer_on_battle_start=False,
            ping_interval=30.0, ping_timeout=60.0, open_timeout=30.0)
        # A chosen team order (bring / lead) for this seat, from the policy (@preview=341256).
        self.player.forced_preview = str(self.opt("preview") or "") or None
        self.player.brain = str(self.opt("brain") or "fast")      # fast | smart | mix
        if self.spec.role == "challenger":
            from .engine_shims.challenge_loop import challenge_loop
            coro = challenge_loop(self.player, self.spec.opponent, self.spec.run_count,
                                  self.spec.battle_format)
        else:
            coro = self.player.accept_challenges(self.spec.opponent, self.spec.run_count)
        self.future = asyncio.run_coroutine_threadsafe(coro, POKE_LOOP)

    def alive(self) -> bool:
        return self.future is not None and not self.future.done()

    def finished_ok(self) -> bool:
        if self.future is None or not self.future.done() or self.future.cancelled():
            return False
        return self.future.exception() is None

    def failure(self) -> str:
        if self.future is not None and self.future.done() and not self.future.cancelled():
            exc = self.future.exception()
            if exc is not None:
                return f"{type(exc).__name__}: {exc}"
        return ""

    def own_results(self) -> list[int]:
        if self.player is None:
            return []
        return [int(bool(b.won)) for b in self.player.battles.values()
                if b.finished and b.won is not None]

    def stop(self) -> None:
        from poke_env.concurrency import POKE_LOOP
        if self.future is not None and not self.future.done():
            self.future.cancel()
        if self.player is not None:
            try:
                asyncio.run_coroutine_threadsafe(
                    self.player.ps_client.stop_listening(), POKE_LOOP).result(timeout=10)
            except Exception:
                pass


# ----------------------------------------------------------------- subprocess
class SubprocessSeat(Seat):
    """Common lifecycle for engines that run as their own OS process."""

    def __init__(self, cfg, spec, log_dir, log=print):
        super().__init__(cfg, spec, log_dir, log)
        self.log_path = self.log_dir / f"{spec.username}.log"
        self.proc: subprocess.Popen | None = None
        self.staged: list[Path] = []

    # engine-specific
    def argv(self) -> list[str]:
        raise NotImplementedError

    def cwd(self) -> Path:
        return ROOT

    def env(self) -> dict:
        return dict(os.environ, PYTHONUNBUFFERED="1")

    def start(self) -> None:
        argv = self.argv()
        self.log(f"spawn {self.engine} {self.spec.username} ({self.spec.role})")
        with open(self.log_path, "wb") as fh:
            self.proc = subprocess.Popen(argv, cwd=str(self.cwd()), stdout=fh,
                                         stderr=subprocess.STDOUT, env=self.env(),
                                         **_popen_kwargs())

    def tail(self, n: int = 40) -> str:
        if not self.log_path.exists():
            return "(no log)"
        return "\n".join(self.log_path.read_text(errors="ignore").splitlines()[-n:])

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def exit_code(self) -> int | None:
        return None if self.proc is None else self.proc.poll()

    def finished_ok(self) -> bool:
        """A worker that completes its run count exits 0. That is success."""
        return self.exit_code() == 0

    def failure(self) -> str:
        rc = self.exit_code()
        if rc not in (None, 0):
            return f"exited with code {rc}:\n{self.tail(15)}"
        return ""

    def rss_mb(self) -> float | None:
        return proc_tree_rss_mb(self.proc.pid) if self.alive() else None

    def own_results(self) -> list[int]:
        if not self.log_path.exists():
            return []
        out = []
        for line in self.log_path.read_text(errors="ignore").splitlines():
            m = re.search(r"\bWinner:\s*(\S*)", line)
            if m:
                out.append(int(m.group(1).strip().lower() == self.spec.username.lower()))
        return out

    def stop(self) -> None:
        terminate(self.proc)
        for p in self.staged:
            try:
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
            except OSError:
                pass

    def staged_team_file(self, suffix: str = ".txt") -> Path:
        d = ROOT / "data" / "staged_teams"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{self.spec.username}{suffix}"
        p.write_text(self.spec.team_export, encoding="utf-8")
        self.staged.append(p)
        return p


class SubprocScriptedSeat(SubprocessSeat):
    engine = "subproc"

    def argv(self) -> list[str]:
        mode = "challenge_user" if self.spec.role == "challenger" else "accept_challenge"
        return [sys.executable, str(SHIMS / "pokeenv_seat.py"),
                "--websocket-uri", self.cfg.websocket,
                "--ps-username", self.spec.username, "--bot-mode", mode,
                "--user-to-challenge", self.spec.opponent,
                "--pokemon-format", self.spec.battle_format,
                "--run-count", str(self.spec.run_count),
                "--team-file", str(self.staged_team_file()),
                "--kind", str(self.cfg.get("engines.subproc.kind", "heuristic")),
                "--preview", str(self.opt("preview") or ""),
                "--brain", str(self.opt("brain") or "fast")]


class FoulPlaySeat(SubprocessSeat):
    engine = "foulplay"

    def cwd(self) -> Path:
        return self.cfg.path_of("engines.foulplay.root")

    def argv(self) -> list[str]:
        fp = self.cfg.get("engines.foulplay")
        a = fp["args"]
        mode = "challenge_user" if self.spec.role == "challenger" else "accept_challenge"
        argv = [foulplay_python(self.cfg, self.spec.battle_format), "run.py",
                a["websocket_uri"], self.cfg.websocket,
                a["username"], self.spec.username,
                a["bot_mode"], mode,
                a["pokemon_format"], self.spec.battle_format,
                a["run_count"], str(self.spec.run_count),
                a["search_time_ms"], str(self.opt("search_time_ms", fp["search_time_ms"])),
                a["search_parallelism"], str(self.opt("search_parallelism", fp["search_parallelism"])),
                a["log_level"], fp["log_level"],
                a["team"], self.staged_team()]
        if self.spec.role == "challenger":
            argv += ["--user-to-challenge", self.spec.opponent]
        # foul-play downloads Smogon usage stats for the format it plays and
        # crashes when none exist (custom games, brand-new formats).
        stats_fmt = fp.get("smogon_stats_format") or ""
        if stats_fmt:
            argv += ["--smogon-stats-format", stats_fmt]
        return argv

    def staged_team(self) -> str:
        """Write the team where foul-play finds it, in the form it wants.

        Directory and naming form are DISCOVERED by preflight
        (probe_foulplay_team_arg): they differ between foul-play versions.
        """
        root_cfg = self.cfg.get("engines.foulplay.team_root") or ""
        form = self.cfg.get("engines.foulplay.team_arg_form") or "{fmt}/{stem}.txt"
        stem, fmt = self.spec.username, self.spec.battle_format
        if form == "__ABS__":
            return str(self.staged_team_file())
        root = Path(root_cfg) if root_cfg else (
            self.cfg.path_of("engines.foulplay.root") / "fp" / "teams" / "teams")
        rel = form.format(fmt=fmt, stem=stem)
        dest = root / (rel if rel.endswith(".txt") else rel + ".txt")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(self.spec.team_export, encoding="utf-8")
        self.staged.append(dest)
        return rel.replace("\\", "/")


# Metamon only knows these tiers; anything else is not a Metamon format.
METAMON_TIERS = ("ubers", "ou", "uu", "nu")


def metamon_gen_tier(battle_format: str) -> tuple[int, str] | None:
    """Formats Metamon was trained on (gen1-9 OU/UU/NU/Ubers)."""
    m = re.fullmatch(r"gen(\d)(ubers|ou|uu|nu)", battle_format.lower())
    return (int(m.group(1)), m.group(2)) if m else None


# Formats Metamon can play through a policy trained on a sibling format.
# Results there are out of distribution and labelled so (see DECISIONS D11).
METAMON_PROXY = {
    re.compile(r"gen9champions(ou|uu|ubers)"): "gen9ou",
}


def metamon_agent_format(battle_format: str, allow_proxy: bool = True) -> tuple[str, bool] | None:
    """(format the policy thinks it plays, is_out_of_distribution) or None."""
    f = battle_format.lower()
    if metamon_gen_tier(f):
        return f, False
    if allow_proxy:
        for pat, agent in METAMON_PROXY.items():
            if pat.fullmatch(f):
                return agent, True
    return None


def dex_dump(cfg, battle_format: str) -> Path:
    """Species/moves of the format's mod as JSON (cached per Showdown commit)."""
    from .showdown import _node, commit
    ps_root = cfg.path_of("server.ps_root")
    out = ROOT / "data" / "cache" / f"dex_{battle_format}_{commit(ps_root)}.json"
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([_node(cfg), str(Path(__file__).parent / "js" / "dump_dex.js"),
                            str(ps_root), battle_format], capture_output=True, text=True,
                           timeout=120)
        if r.returncode != 0:
            raise EngineError(f"dex dump failed: {r.stderr[-300:]}")
        out.write_text(r.stdout, encoding="utf-8")
    return out


class MetamonSeat(SubprocessSeat):
    """Metamon via its own `evaluate --eval_type challenge` entry point.

    Launched through engine_shims/metamon_launch.py, which adds a CPU
    sliding-window attention fallback when flash-attn is unavailable.
    """

    engine = "metamon"

    def cwd(self) -> Path:
        return self.cfg.path_of("engines.metamon.root")

    def cache_dir(self) -> Path:
        return self.cfg.path_of("engines.metamon.cache_dir")

    def env(self) -> dict:
        env = super().env()
        env["METAMON_CACHE_DIR"] = str(self.cache_dir())
        mapped = metamon_agent_format(self.spec.battle_format,
                                      bool(self.cfg.get("engines.metamon.allow_proxy_formats", True)))
        if mapped and mapped[1]:
            env["POKELAB_REAL_FORMAT"] = self.spec.battle_format
            env["POKELAB_AGENT_FORMAT"] = mapped[0]
            env["POKELAB_DEX_AUGMENT"] = str(dex_dump(self.cfg, self.spec.battle_format))
        if not self.cfg.get("engines.metamon.attention_shim", True):
            env["POKELAB_ATTENTION_SHIM"] = "0"
        threads = self.cfg.get("engines.metamon.torch_threads")
        if threads:
            env["OMP_NUM_THREADS"] = env["MKL_NUM_THREADS"] = str(threads)
        return env

    def argv(self) -> list[str]:
        mm = self.cfg.get("engines.metamon") or {}
        mapped = metamon_agent_format(self.spec.battle_format,
                                      bool(mm.get("allow_proxy_formats", True)))
        if mapped is None:
            raise EngineError(
                f"Metamon only plays gen1-9 {'/'.join(METAMON_TIERS)} (plus proxied "
                f"Champions formats); {self.spec.battle_format} is not one of them")
        gen, tier = metamon_gen_tier(mapped[0])
        seat_key = "opp" if self.spec.role == "acceptor" else "my"
        pol = self.spec.policy
        agent = ((pol.agent if pol and pol.agent else None)
                 or mm.get(f"{seat_key}_agent") or mm.get("agent") or "Kakuna")
        argv = [venv_python(mm.get("python")), str(SHIMS / "metamon_launch.py"), "--",
                "--eval_type", "challenge", "--agent", str(agent),
                "--username", self.spec.username,
                "--opponent_username", self.spec.opponent,
                "--role", self.spec.role,
                "--gens", str(gen), "--formats", tier,
                "--total_battles", str(self.spec.run_count),
                "--team_set", self.stage_team_set(),
                "--temperature", str(self.opt("temperature", 1.0))]
        ckpt = ((pol.get("checkpoint") if pol else None)
                or mm.get(f"{seat_key}_checkpoint") or mm.get("checkpoint"))
        if ckpt not in (None, ""):
            argv += ["--checkpoints", str(ckpt)]
        if mm.get("battle_backend"):
            argv += ["--battle_backend", str(mm["battle_backend"])]
        if self.opt("team_preview_checkpoint"):
            argv += ["--team_preview_checkpoint", str(self.opt("team_preview_checkpoint"))]
            if self.opt("team_preview_argmax", False):
                argv.append("--team_preview_use_argmax")
        return argv

    def stage_team_set(self) -> str:
        """A one-team custom TeamSet under METAMON_CACHE_DIR/teams/<name>/<fmt>/."""
        name = f"pokelab_{self.spec.username}"
        d = self.cache_dir() / "teams" / name
        # Under the real format AND the policy's format: Metamon's TeamSet
        # looks the team up by the (possibly aliased) agent format.
        fmts = {self.spec.battle_format.lower()}
        mapped = metamon_agent_format(self.spec.battle_format)
        if mapped:
            fmts.add(mapped[0])
        for fmt in fmts:
            (d / fmt).mkdir(parents=True, exist_ok=True)
            (d / fmt / f"team.{fmt}_team").write_text(self.spec.team_export, encoding="utf-8")
        self.staged.append(d)
        return name


SEAT_CLASSES: dict[str, type[Seat]] = {
    "scripted": ScriptedSeat,
    "subproc": SubprocScriptedSeat,
    "foulplay": FoulPlaySeat,
    "metamon": MetamonSeat,
}


def make_seat(policy, cfg, spec: SeatSpec, log_dir: Path, log=print) -> Seat:
    """`policy` is an engine name or a full policy string (see Policy)."""
    import dataclasses
    pol = parse_policy(policy)
    spec = dataclasses.replace(spec, policy=pol)
    return SEAT_CLASSES[pol.engine](cfg, spec, log_dir, log)


def engine_available(engine: str, cfg) -> tuple[bool, str]:
    """Cheap pre-flight so the UI can grey out engines that aren't installed.
    Accepts an engine name or a full policy string."""
    try:
        engine = parse_policy(engine).engine
    except EngineError as e:
        return False, str(e)
    if engine in ("scripted", "subproc"):
        try:
            import poke_env  # noqa: F401
            return True, "ready"
        except ImportError:
            return False, "poke-env not installed"
    if engine not in IMPORT_PROBE:
        return False, f"unknown engine {engine!r}"
    root = cfg.path_of(f"engines.{engine}.root")
    if not root.exists():
        return False, f"not found at {root}"
    py_cfg = cfg.get(f"engines.{engine}.python") or ""
    if not py_cfg:
        return False, "no interpreter configured (needs its own venv)"
    py = venv_python(py_cfg)
    if engine == "foulplay":
        py = foulplay_python(cfg, cfg.get("battle_format", "gen9ou"))
    if not Path(py).exists():
        return False, f"interpreter missing: {py}"
    ok, why = interpreter_can_import(py, IMPORT_PROBE[engine], cwd=root)
    if not ok:
        return False, f"{Path(py).name} cannot import {IMPORT_PROBE[engine]}: {why}"
    return True, f"ready ({py})"


# ----------------------------------------------------------------- foul-play build check
def foulplay_build(cfg, battle_format: str) -> tuple[str, str]:
    """(interpreter, feature it was built with) to use for a format.

    poke-engine is compiled for ONE generation/feature, so gen 9 (Tera) and
    Champions (Mega) need separate venvs. `engines.foulplay.builds` maps
    feature -> interpreter (written by setup/install-engines.sh); the plain
    `python` / `engine_feature` pair is the default build.
    """
    fp = cfg.get("engines.foulplay") or {}
    need = foulplay_required_feature(battle_format)
    builds = dict(fp.get("builds") or {})
    if fp.get("python") and fp.get("engine_feature"):
        builds.setdefault(fp["engine_feature"], fp["python"])
    if need in builds:
        return venv_python(builds[need]), need
    return venv_python(fp.get("python")), fp.get("engine_feature") or ""


def foulplay_python(cfg, battle_format: str) -> str:
    return foulplay_build(cfg, battle_format)[0]


def foulplay_required_feature(battle_format: str) -> str:
    """The poke-engine cargo feature a format needs.

    poke-engine 0.0.48 features: gen1..gen9, terastallization (= gen9 + Tera),
    champions. Plain `gen9` is gen 9 WITHOUT Tera, which is what v13's setup
    scripts built: foul-play then never terastallized and nothing errored.
    """
    f = battle_format.lower()
    if "champions" in f:
        return "champions"
    m = re.match(r"gen(\d)", f)
    gen = int(m.group(1)) if m else 9
    return "terastallization" if gen == 9 else f"gen{gen}"
