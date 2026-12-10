"""Time-budgeted, resumable sessions: optimize, confirm, ablate.

Everything a session needs to continue is in SQLite:

* `sessions`       mode, budget used, RNG state, the mode's state machine
                   (JSON), field id, usage month, Showdown commit, config
* `session_jobs`   the plan: (candidate, opponent, k battles), written
                   BEFORE it runs, in the same transaction as the state that
                   produced it
* `battles`        results, tagged with job_id. Completed counts and all
                   posteriors are DERIVED from these rows, never cached, so
                   they cannot drift out of sync with what was played.
* `session_candidates` every team version, with parent and change (lineage)

Kill safety: Showdown writes a log for every finished battle, and seat_map
records which usernames each job used. On resume, jobs left "running" by a
killed process get their finished battles recovered from the server logs,
then continue with whatever is missing. Nothing is lost or counted twice;
at most the unfinished battles of in-flight jobs are replayed.

Equivalence of 2 x 1 h and 1 x 2 h: decisions happen only between jobs, are a
function of (stored state, stored RNG state, recorded battles), and the
budget is the sum of time used across sessions.
"""
from __future__ import annotations

import copy
import hashlib
import json
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from . import db, teams as teamlib
from .seqstats import (SPRT, Record, objective_value, pair_counts, paired_delta, prob_best,
                       prob_greater, top_two_thompson, weighted_estimate)

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {
    "sweeps": 2,
    "objective": "mean-cvar",      # mean | mean-cvar | worst  (master prompt default)
    "lambda": 0.5,
    "cvar_alpha": 0.1,
    "init_battles_per_opp": 2,
    "job_size": 2,
    "screen_battles_per_slot": 160,
    "screen_battles_per_neighbour": 16,   # slot budget = max(per_slot, this x neighbours)
    "challenge_min_prob": 0.5,     # out of screening budget: challenge only if P(> inc) >= this
    "screen_min_per_cand": 6,
    "screen_stop_prob": 0.8,
    "prune_prob": 0.15,
    "guard_prob": 0.5,
    "max_neighbours": 10,
    "max_species_swaps": 2,        # §10 default: recommend at most 2 species changes
    "swap_candidates": 3,          # species-swap neighbours per slot
    "blame_order": True,           # visit most-blamed slots first
    "candidate_threshold": 0.05,
    "max_job_failures": 3,
    "sprt": {"delta0": 0.0, "delta1": 0.05, "alpha": 0.05, "beta": 0.2, "max_pairs": 1500},
    "confirm_per_opp": 20,
    "ablate_per_opp": 4,
}


def _mem_available_mb() -> float | None:
    try:
        for line in open("/proc/meminfo"):
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024
    except OSError:
        pass
    return None


def stable_seed(*parts: str) -> int:
    import hashlib
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:8], 16)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_budget(text: str | None) -> float | None:
    """'2h', '90m', '45s', '1h30m' -> seconds."""
    if not text:
        return None
    import re
    total, found = 0.0, False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([hms])", text.lower()):
        found = True
        total += float(num) * {"h": 3600, "m": 60, "s": 1}[unit]
    if not found:
        total = float(text)
    return total


def _rng_dump(rng: random.Random) -> str:
    v, internal, gauss = rng.getstate()
    return json.dumps([v, list(internal), gauss])


def _rng_load(text: str) -> random.Random:
    v, internal, gauss = json.loads(text)
    r = random.Random()
    r.setstate((v, tuple(internal), gauss))
    return r


def team_key(export: str) -> str:
    return hashlib.sha256(teamlib.normalize_export(export).encode()).hexdigest()[:12]


class SessionError(RuntimeError):
    pass


class Session:
    """One persisted session. Use Session.create(...) or Session.open(...)."""

    def __init__(self, cfg, session_id: str, log=print):
        self.cfg = cfg
        self.id = session_id
        self.log = log
        self.con = db.connect(cfg.path_of("storage.db"))
        self.lock = threading.RLock()
        self.stop_flag = threading.Event()
        self.pause_flag = threading.Event()
        self.resume_flag = threading.Event()
        self.quit_flag = threading.Event()
        row = self.con.execute("SELECT * FROM sessions WHERE session_id=?",
                               (session_id,)).fetchone()
        if row is None:
            raise SessionError(f"no session {session_id!r}")
        self.row = dict(row)
        self.params = {**DEFAULTS, **json.loads(self.row["config_json"]).get("params", {})}
        scfg = json.loads(self.row["config_json"]).get("cfg")
        if scfg:
            # A session always runs with the configuration it was created with.
            from .config import Config
            self.cfg = Config(scfg, None)
        self.rng = _rng_load(self.row["rng_state"])
        self.state = json.loads(self.row["state_json"] or "{}")
        self._teams: dict[str, teamlib.Team] = {}
        self._opps = None
        self.runner = None

    # ------------------------------------------------------------ create/open
    @classmethod
    def create(cls, cfg, mode: str, *, name: str = "", budget_s: float | None = None,
               budget_battles: int | None = None, params: dict | None = None,
               team_export: str | None = None, field_id: str | None = None,
               parent: str | None = None, state: dict | None = None, log=print) -> "Session":
        from . import field as fieldmod
        from .capabilities import engine_detail
        from .showdown import commit
        con = db.connect(cfg.path_of("storage.db"))
        fmt = cfg["battle_format"]
        f = fieldmod.load(cfg, field_id or cfg.get("teams.field") or "latest", fmt)
        sid = f"{mode}-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
        p = {**DEFAULTS, **(cfg.get("optimize") or {}).get("session", {}), **(params or {})}
        seed = int(p.get("seed", cfg.get("seed", 7)))
        rng = random.Random(seed)
        st = dict(state or {})
        st.setdefault("phase", "init")
        original = None
        if team_export:
            original = team_key(team_export)
            st.setdefault("incumbent", original)
        conf = {"params": p, "cfg": copy.deepcopy(cfg.raw)}
        con.execute(
            "INSERT INTO sessions (session_id, mode, name, status, created_at, updated_at, "
            "format, field_id, usage_key, ps_commit, git_sha, my_engine, opp_engine, "
            "engine_detail, config_json, config_hash, budget_s, budget_battles, rng_state, "
            "state_json, original_key, champion_key, parent_session) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, mode, name or sid, "new", _now(), _now(), fmt, f.field_id,
             (f.meta.get("usage") or {}).get("key"), commit(cfg.path_of("server.ps_root")),
             cfg.git_sha, cfg.get("engines.my_seat"), cfg.get("engines.opp_seat"),
             json.dumps({"my": engine_detail(cfg, cfg.get("engines.my_seat")),
                         "opp": engine_detail(cfg, cfg.get("engines.opp_seat"))}),
             json.dumps(conf, default=str), cfg.hash, budget_s, budget_battles,
             _rng_dump(rng), json.dumps(st), original, original, parent))
        s = cls(cfg, sid, log)
        if team_export:
            s.add_candidate(team_export, parent=None, change="original")
        s.event("created", {"mode": mode, "field": f.field_id, "params": p})
        log(f"session {sid} created ({mode}, field {f.field_id})")
        return s

    @classmethod
    def open(cls, cfg, session_id: str, log=print) -> "Session":
        return cls(cfg, session_id, log)

    # ------------------------------------------------------------ persistence
    def event(self, kind: str, payload: dict) -> None:
        with self.lock:
            self.con.execute("INSERT INTO session_events (session_id, at, kind, payload_json) "
                             "VALUES (?,?,?,?)", (self.id, _now(), kind,
                                                  json.dumps(payload, default=str)))

    def save(self, new_jobs: list[dict] | None = None, **fields) -> None:
        """Persist state + RNG (+ newly planned jobs) in ONE transaction."""
        with self.lock:
            self.con.execute("BEGIN IMMEDIATE")
            try:
                sets = {"state_json": json.dumps(self.state, default=str),
                        "rng_state": _rng_dump(self.rng), "updated_at": _now(), **fields}
                self.con.execute(
                    f"UPDATE sessions SET {', '.join(f'{k}=?' for k in sets)} "
                    "WHERE session_id=?", (*sets.values(), self.id))
                step = self.state.get("step", 0)
                for j in new_jobs or []:
                    self.con.execute(
                        "INSERT INTO session_jobs (job_id, session_id, step, epoch, purpose, "
                        "candidate_key, matchup_id, target, pair_group, status, created_at, "
                        "my_engine, opp_engine) VALUES (?,?,?,?,?,?,?,?,?, 'pending', ?,?,?)",
                        (uuid.uuid4().hex[:12], self.id, step, self.row.get("epoch") or 0,
                         j["purpose"], j["cand"], j["opp"], j["k"], j.get("group"), _now(),
                         j.get("my_engine"), j.get("opp_engine")))
                self.con.execute("COMMIT")
            except BaseException:
                self.con.execute("ROLLBACK")
                raise
            self.row.update(fields)

    def add_candidate(self, export: str, parent: str | None, change: str,
                      slot: int | None = None) -> str:
        export = teamlib.normalize_export(export)
        key = team_key(export)
        with self.lock:
            self.con.execute(
                "INSERT OR IGNORE INTO session_candidates (session_id, key, export, parent_key, "
                "change, slot, created_at, status) VALUES (?,?,?,?,?,?,?, 'new')",
                (self.id, key, export, parent, change, slot, _now()))
        return key

    def candidate_export(self, key: str) -> str:
        with self.lock:
            r = self.con.execute("SELECT export FROM session_candidates WHERE session_id=? "
                                 "AND key=?", (self.id, key)).fetchone()
        if r is None:
            raise SessionError(f"unknown candidate {key}")
        return r["export"]

    def team(self, key: str) -> teamlib.Team:
        if key not in self._teams:
            d = ROOT / "data" / "candidates"
            d.mkdir(parents=True, exist_ok=True)
            p = d / f"{key}.txt"
            p.write_text(self.candidate_export(key), encoding="utf-8")
            self._teams[key] = teamlib.load_team(p, f"cand/{key}")
        return self._teams[key]

    # ------------------------------------------------------------ opponents
    def opponents(self, holdout: bool = False) -> tuple[dict, dict]:
        """({matchup_id: Team}, {matchup_id: weight}) for a split of the field."""
        from . import field as fieldmod
        f = fieldmod.load(self.cfg, self.row["field_id"])
        teams, weights = {}, {}
        for t in f.split(holdout):
            tt = teamlib.load_team(t.path, f"field/{Path(t.path).stem}")
            teams[tt.path.stem] = tt
            weights[tt.path.stem] = t.weight
        return teams, weights

    def resolve_policy(self, text: str | None) -> str | None:
        """Symbolic seats -> concrete policy strings, decided at plan time.

        @humanlike / @ceiling   evaluation.humanlike / evaluation.ceiling
        @pool                   a member of evaluation.pool, drawn by weight
        @pool:NAME              a member of config/pools/NAME.yaml
        anything else           returned unchanged (engine or policy string)
        Draws use the session RNG and the result is stored on the job, so a
        resumed session replays exactly the same opponents."""
        if not text or not str(text).startswith("@"):
            return text
        from . import pools as pl
        t = str(text)
        if t in ("@humanlike", "@ceiling"):
            es = pl.eval_seats(self.cfg)
            return str(es.humanlike if t == "@humanlike" else es.ceiling)
        if t == "@pool" or t.startswith("@pool:"):
            name = t.split(":", 1)[1] if ":" in t else (self.cfg.get("evaluation.pool") or "")
            if not name:
                raise SessionError("@pool used but evaluation.pool is not set")
            cache = self.__dict__.setdefault("_pool_cache", {})
            if name not in cache:
                cache[name] = pl.load(name)
                used = self.state.setdefault("pools_used", {})
                used[cache[name].name] = cache[name].as_dict()
            return str(cache[name].draw(self.rng).policy)
        raise SessionError(f"unknown symbolic seat {t!r} (@humanlike, @ceiling, @pool[:NAME])")

    def pick_opponent(self, weights: dict[str, float]) -> str:
        keys = sorted(weights)
        return self.rng.choices(keys, [weights[k] for k in keys])[0]

    # ------------------------------------------------------------ queries
    def records(self, cand: str, purposes: tuple[str, ...] | None = None,
                all_epochs: bool = False) -> dict[str, Record]:
        q = ("SELECT b.matchup_id m, COALESCE(SUM(b.won),0) w, COUNT(*) n FROM battles b "
             "JOIN session_jobs j ON j.job_id=b.job_id WHERE j.session_id=? AND "
             "j.candidate_key=? AND b.won IS NOT NULL")
        args: list = [self.id, cand]
        if purposes:
            q += f" AND j.purpose IN ({','.join('?' * len(purposes))})"
            args += list(purposes)
        if not all_epochs:
            q += " AND j.epoch=?"
            args.append(self.row.get("epoch") or 0)
        q += " GROUP BY b.matchup_id"
        return {r["m"]: Record(int(r["w"]), int(r["n"])) for r in self.con.execute(q, args)}

    def job_results(self, job_id: str) -> list[int]:
        return [int(r["won"]) for r in self.con.execute(
            "SELECT won FROM battles WHERE job_id=? AND won IS NOT NULL ORDER BY rowid",
            (job_id,))]

    def pending_jobs(self) -> list[dict]:
        rows = self.con.execute(
            "SELECT j.*, (SELECT COUNT(*) FROM battles b WHERE b.job_id=j.job_id) done "
            "FROM session_jobs j WHERE session_id=? AND status IN ('pending','running') "
            "ORDER BY created_at, job_id", (self.id,)).fetchall()
        return [dict(r) for r in rows]

    def battles_played(self) -> int:
        return self.con.execute("SELECT COUNT(*) FROM battles WHERE run_id=?",
                                (self.id,)).fetchone()[0]

    # ------------------------------------------------------------ kill recovery
    def recover_orphans(self) -> int:
        """Record battles that finished in jobs a killed process left 'running'."""
        from .battlelog import ServerLogWatcher
        from .telemetry import record_server_battle
        rows = self.con.execute("SELECT * FROM session_jobs WHERE session_id=? AND "
                                "status='running'", (self.id,)).fetchall()
        if not rows:
            return 0
        oldest = min(datetime.fromisoformat(r["created_at"]).timestamp() for r in rows)
        w = ServerLogWatcher.for_cfg(self.cfg, self.row["format"], since=oldest - 120)
        w.scan()
        got = 0
        for j in rows:
            for sm in self.con.execute("SELECT * FROM seat_map WHERE job_id=? AND is_me=1",
                                       (j["job_id"],)).fetchall():
                for b in w.battles_between(sm["username"], sm["peer"] or ""):
                    opp_team_id = ""
                    got += record_server_battle(
                        self.con, b, run_id=self.id, matchup_id=j["matchup_id"],
                        my_username=sm["username"],
                        my_engine=j["my_engine"] or self.row["my_engine"],
                        opp_engine=j["opp_engine"] or self.row["opp_engine"],
                        my_team_id=j["candidate_key"],
                        opp_team_id=opp_team_id, shard=0, job_id=j["job_id"])
            self.con.execute("UPDATE session_jobs SET status='pending' WHERE job_id=?",
                             (j["job_id"],))
        if got:
            self.log(f"[resume] recovered {got} finished battle(s) from interrupted jobs")
        return got

    # ------------------------------------------------------------ drift check
    def drift(self) -> list[str]:
        """What changed since the session was created (meta snapshot, server)."""
        from . import field as fieldmod
        from .showdown import commit
        out = []
        try:
            latest = fieldmod.load(self.cfg, "latest", self.row["format"])
            if latest.field_id != self.row["field_id"]:
                out.append(f"a newer field exists ({latest.field_id}; usage "
                           f"{(latest.meta.get('usage') or {}).get('key')}) than this "
                           f"session's {self.row['field_id']} ({self.row['usage_key']})")
        except Exception:
            pass
        c = commit(self.cfg.path_of("server.ps_root"))
        if c != self.row["ps_commit"]:
            out.append(f"Showdown changed ({self.row['ps_commit']} -> {c}): mechanics or "
                       "legality may differ")
        return out

    def remeasure(self) -> None:
        """Start a new epoch: posteriors ignore older battles; the incumbent is
        measured again before any further decision."""
        epoch = int(self.row.get("epoch") or 0) + 1
        self.state["phase"] = "init"
        self.state["remeasured_at_step"] = self.state.get("step", 0)
        self.save(epoch=epoch)
        self.event("remeasure", {"epoch": epoch})
        self.log(f"[resume] new epoch {epoch}: the incumbent will be re-measured")

    # ------------------------------------------------------------ main loop
    def budget_left(self) -> tuple[bool, str]:
        used_s = float(self.row.get("used_s") or 0)
        used_b = self.battles_played()
        if self.row.get("budget_s") and used_s >= float(self.row["budget_s"]):
            return False, f"time budget used ({used_s/60:.1f} min)"
        if self.row.get("budget_battles") and used_b >= int(self.row["budget_battles"]):
            return False, f"battle budget used ({used_b})"
        return True, ""

    def run(self, extra_budget_s: float | None = None, extra_battles: int | None = None) -> dict:
        from .runner import BatchRunner
        from .sdtools import ShowdownTools
        if extra_budget_s:
            self.save(budget_s=float(self.row.get("used_s") or 0) + extra_budget_s)
        if extra_battles:
            self.save(budget_battles=self.battles_played() + extra_battles)
        self.recover_orphans()
        self.runner = BatchRunner(self.cfg, log=self.log, jobs_only=True)
        self.runner.stop_flag = self.stop_flag
        mode = _mode_class(self.row["mode"])(self)
        workers = max(1, int(self.cfg.get("batch.workers") or 1))
        self.save(status="running")
        mark = time.time()

        def tick():
            nonlocal mark
            now = time.time()
            self.save(used_s=float(self.row.get("used_s") or 0) + (now - mark))
            mark = now

        status = "running"
        with ShowdownTools(self.cfg) as sd:
            mode.sd = sd
            while True:
                while not self.stop_flag.is_set():
                    jobs = self.pending_jobs()
                    if not jobs:
                        ok, why = self.budget_left()
                        if not ok:
                            self.log(f"[session] stopping: {why}")
                            status = "paused"
                            break
                        self.state["step"] = self.state.get("step", 0) + 1
                        planned = mode.plan(workers + self.helper_slots())
                        if planned is None:
                            status = "done"
                            break
                        self.save(new_jobs=planned)
                        continue
                    ok, why = self.budget_left()
                    if not ok:
                        # Planned-but-unplayed jobs stay pending for the next resume.
                        self.log(f"[session] stopping: {why} ({len(jobs)} planned job(s) kept)")
                        status = "paused"
                        break
                    self._execute(jobs, workers)
                    tick()
                tick()
                if status != "running" or not self.pause_flag.is_set() or self.quit_flag.is_set():
                    break
                if not self._wait_paused():
                    break
                mark = time.time()
        if self.stop_flag.is_set() and status == "running":
            status = "paused"
        self.save(status=status)
        summary = mode.summary()
        self.event("stopped", {"status": status, **summary})
        return {"status": status, **summary}

    # ------------------------------------------------------------ warm pause
    def pause(self) -> None:
        """Stop the battles now and wait, with everything still loaded."""
        self.pause_flag.set()
        self.stop_flag.set()

    def resume(self) -> None:
        self.resume_flag.set()

    def quit(self) -> None:
        self.quit_flag.set()
        self.stop_flag.set()
        self.resume_flag.set()

    def _wait_paused(self) -> bool:
        """Paused in place. True when resumed, False to end the process (quit,
        or idle so long that the memory is better freed; a later resume then
        starts cold)."""
        idle = float(self.params.get("pause_idle_s") or 1800)
        self.save(status="paused")
        self.event("paused", {"warm": True})
        self.log("[session] paused (warm; resumes instantly)")
        self.resume_flag.clear()
        t0 = time.time()
        while not self.resume_flag.wait(0.25):
            if self.quit_flag.is_set() or time.time() - t0 > idle:
                break
        if self.quit_flag.is_set() or not self.resume_flag.is_set():
            self.log("[session] paused; process ends" + (" (idle)" if not self.quit_flag.is_set() else ""))
            return False
        self.resume_flag.clear()
        self.pause_flag.clear()
        self.stop_flag.clear()
        self.recover_orphans()
        self.save(status="running")
        self.event("resumed", {"warm": True})
        self.log("[session] resumed")
        return True


    def _execute(self, jobs: list[dict], workers: int) -> None:
        import queue as _q
        helpers = self._helpers()
        slots: _q.Queue = _q.Queue()
        for h in helpers:                                # helper PCs first, so small batches use them
            for _ in range(max(1, int(h.info.get("cores") or 1))):
                slots.put(h)
        for _ in range(workers):
            slots.put(None)                              # a local battle slot

        def one(j):
            remaining = j["target"] - j["done"]
            if remaining <= 0:
                return j, 0, None
            # Worker threads never touch the main thread's connection: one
            # sqlite3 connection used from two threads at once raised
            # "database is locked" mid-transaction (found in Phase 2 testing).
            c2 = db.connect(self.cfg.path_of("storage.db"))
            c2.execute("UPDATE session_jobs SET status='running' WHERE job_id=?", (j["job_id"],))
            c2.close()
            opp_teams = self._opp_cache()
            mine = self.team(j["candidate_key"])
            opp = opp_teams[j["matchup_id"]]
            slot = slots.get()
            try:
                if slot is not None and not self.stop_flag.is_set():
                    try:
                        return (j, *self._play_remote(slot, j, mine, opp, remaining))
                    except Exception as e:                # noqa: BLE001 - played here instead
                        self.log(f"[helper] {slot.host}: {e}; playing this job here")
                n, err = self.runner.play_job(mine, opp, remaining, run_id=self.id,
                                              matchup=j["matchup_id"], job_id=j["job_id"],
                                              my_engine=j.get("my_engine"),
                                              opp_engine=j.get("opp_engine"))
                return j, n, err
            finally:
                slots.put(slot)

        # Materialise team files and opponent teams HERE, on the thread that owns
        # self.con. Worker threads then only read caches (found in the Phase 3
        # build acceptance run: a worker reading self.con while the main thread
        # wrote raised sqlite3.InterfaceError).
        local = self._mem_workers(jobs, workers)
        remote = sum(max(1, int(h.info.get("cores") or 1)) for h in helpers)
        if local < workers:                               # memory cap: fewer local slots
            keep = [slots.get() for _ in range(slots.qsize())]
            slots = _q.Queue()
            for x in [x for x in keep if x is not None] + [None] * local:
                slots.put(x)
        total = local + remote
        batch = jobs[: total * 2]
        self._check_engines(batch)
        self._opp_cache()
        for j in batch:
            self.team(j["candidate_key"])
        with ThreadPoolExecutor(max_workers=total) as pool:
            futs = [pool.submit(one, j) for j in batch]
            for fut in as_completed(futs):
                j, n, err = fut.result()
                done = self.con.execute("SELECT COUNT(*) FROM battles WHERE job_id=?",
                                        (j["job_id"],)).fetchone()[0]
                if done >= j["target"]:
                    st, msg = "done", None
                elif err is not None and not self.stop_flag.is_set():
                    fails = int((j.get("error") or "0|").split("|", 1)[0] or 0) + 1
                    msg = f"{fails}|{repr(err)[:300]}"
                    st = "failed" if fails >= int(self.params["max_job_failures"]) else "pending"
                    self.log(f"[session] job {j['job_id']} ({j['purpose']}) error {fails}: {err}")
                else:
                    st, msg = "pending", j.get("error")
                with self.lock:
                    self.con.execute("UPDATE session_jobs SET status=?, error=? WHERE job_id=?",
                                     (st, msg, j["job_id"]))

    # ------------------------------------------------------------ helper PCs
    def _helpers(self) -> list:
        """Helper PCs that answer (checked every 5 minutes; none unless set up)."""
        now = time.time()
        if now - getattr(self, "_helpers_at", 0) > 300:
            self._helpers_at = now
            try:
                from . import helper
                self._helper_list = helper.available(log=self.log) if helper.configured() else []
            except Exception as e:                    # noqa: BLE001
                self.log(f"[helper] not used: {e}")
                self._helper_list = []
        return [h for h in getattr(self, "_helper_list", []) if time.time() >= h.down_until]

    def helper_slots(self) -> int:
        return sum(max(1, int(h.info.get("cores") or 1)) for h in self._helpers())

    def _play_remote(self, h, j: dict, mine, opp, k: int) -> tuple[int, BaseException | None]:
        my_eng = j.get("my_engine") or self.cfg.get("engines.my_seat")
        opp_eng = j.get("opp_engine") or self.cfg.get("engines.opp_seat")
        box: dict = {}

        def call():
            try:
                box["r"] = h.play({"format": self.row["format"], "my_export": mine.export,
                                   "opp_export": opp.export, "k": k, "my_engine": my_eng,
                                   "opp_engine": opp_eng})
            except BaseException as e:            # noqa: BLE001
                box["e"] = e
        t = threading.Thread(target=call, daemon=True)
        t.start()
        while t.is_alive():
            if self.stop_flag.is_set():           # pause/stop at once; the job is replayed later
                from .runner import Cancelled
                return 0, Cancelled()
            t.join(0.25)
        if "e" in box:
            raise box["e"]
        r = box["r"]
        if not r.get("my_name"):
            raise RuntimeError(r.get("error") or "the helper played no battle")
        n = self.runner.record_remote(r.get("battles") or [], r["my_name"], mine=mine, opp_team=opp,
                                      run_id=self.id, matchup=j["matchup_id"], job_id=j["job_id"],
                                      engines=(my_eng, opp_eng), host=h.host)
        err = RuntimeError(r["error"]) if r.get("error") else None
        return n, err

    def _check_engines(self, batch: list[dict]) -> None:
        """Fail fast (once, clearly) if a job needs an engine that isn't installed."""
        from .engines import engine_available
        ok_cache = self.__dict__.setdefault("_engine_ok", {})
        for j in batch:
            for pol in (j.get("my_engine") or self.cfg.get("engines.my_seat"),
                        j.get("opp_engine") or self.cfg.get("engines.opp_seat")):
                base = str(pol).split("@")[0].split(":")[0]
                if base not in ok_cache:
                    ok_cache[base] = engine_available(base, self.cfg)
                ok, why = ok_cache[base]
                if not ok:
                    raise SessionError(f"job {j['job_id']} needs {pol}, which is unavailable: "
                                       f"{why}. Install it, or change the pool/seats, then "
                                       f"`pokelab resume {self.id}`.")

    def _mem_workers(self, jobs: list[dict], workers: int) -> int:
        """Cap concurrency so the Metamon seats of parallel jobs fit in RAM.

        Each Metamon seat is a separate process holding a model (~1.7 GB peak
        for Abra/Kakuna on CPU, measured by `calibrate`). Two workers with
        Metamon on both seats need ~7 GB; on an 8 GB machine that is an OOM
        kill, not a slowdown."""
        from .pools import metamon_seats
        per_seat = float(self.cfg.get("evaluation.metamon_seat_mb") or 1900)
        mm = 0
        for j in jobs[: workers * 2]:
            mm = max(mm, metamon_seats([j.get("my_engine") or self.cfg.get("engines.my_seat"),
                                        j.get("opp_engine") or self.cfg.get("engines.opp_seat")]))
        if not mm:
            return workers
        avail = _mem_available_mb()
        if avail is None:
            return workers
        cap = max(1, int((avail - 700) // (mm * per_seat)))
        if cap < workers:
            if not getattr(self, "_mem_warned", False):
                self.log(f"[session] {avail:.0f} MB free, {mm} Metamon seat(s) per battle "
                         f"(~{per_seat:.0f} MB each): running {cap} worker(s) instead of {workers}")
                self._mem_warned = True
            return cap
        return workers

    def _opp_cache(self) -> dict:
        if self._opps is None:
            a, _ = self.opponents(False)
            b, _ = self.opponents(True)
            self._opps = {**a, **b}
        return self._opps

    def stop(self) -> None:
        self.stop_flag.set()


# ====================================================================== modes
class Mode:
    def __init__(self, s: Session):
        self.s = s
        self.p = s.params
        self.sd = None

    def obj_kw(self) -> dict:
        return {"objective": self.p["objective"], "lam": float(self.p["lambda"]),
                "cvar_alpha": float(self.p["cvar_alpha"])}

    def plan(self, workers: int) -> list[dict] | None:
        raise NotImplementedError

    def summary(self) -> dict:
        return {}


class OptimizeMode(Mode):
    """Coordinate descent over slots (v13's structure) with:

    screening: top-two Thompson over the slot's legal neighbours;
    challenge: paired SPRT of the screening winner vs the incumbent on FRESH
               battles; accept only on an SPRT pass (+ objective guard).
    """

    def __init__(self, s):
        super().__init__(s)
        self.opps, self.w = s.opponents(False)
        self.space = None
        self.usage = None

    # ---- helpers
    def _usage(self):
        if self.usage is None:
            from . import usage as usage_mod
            import re
            key = self.s.row.get("usage_key") or ""
            m = re.fullmatch(r"(.+)-(\d+)@(\d{4}-\d{2})", key)
            try:
                if not m:
                    raise ValueError(f"no usage stats recorded for this field ({key!r})")
                self.usage = usage_mod.load(m.group(1), int(m.group(2)), m.group(3),
                                            log=self.s.log)
            except Exception as exc:
                self.s.log(f"[optimize] usage-based neighbours unavailable: {exc}")
                self.usage = False
        return self.usage or None

    def _space(self):
        if self.space is None:
            from .neighbours import load_space
            self.space = load_space(self.s.cfg.path_of("optimize.space_file"))
        return self.space

    def _jobs(self, cand: str, n_jobs: int, purpose: str) -> list[dict]:
        k = int(self.p["job_size"])
        return [{"purpose": purpose, "cand": cand, "opp": self.s.pick_opponent(self.w), "k": k}
                for _ in range(n_jobs)]

    # ---- state machine
    def plan(self, workers: int) -> list[dict] | None:
        st = self.s.state
        while True:
            ph = st.get("phase", "init")
            if ph == "init":
                st.update(phase="measuring", sweep=st.get("sweep", 0), slot=st.get("slot", 0),
                          improved=False)
                k = int(self.p["init_battles_per_opp"])
                return [{"purpose": "measure", "cand": st["incumbent"], "opp": o, "k": k}
                        for o in sorted(self.w)]
            if ph == "measuring":
                st["phase"] = "slot_start"
                self._log_incumbent("incumbent measured")
                self._order_slots()
                continue
            if ph == "slot_start":
                if not self._start_slot():
                    self._advance()
                continue
            if ph == "screen":
                jobs = self._screen(workers)
                if jobs is not None:
                    return jobs
                continue
            if ph == "challenge":
                jobs = self._challenge(workers)
                if jobs is not None:
                    return jobs
                continue
            if ph == "done":
                self.s.save(champion_key=st["incumbent"])
                return None

    def _slot(self) -> int:
        """Team slot being worked on (st['slot'] is the visit position)."""
        st = self.s.state
        order = st.get("order") or list(range(6))
        return order[st["slot"]] if st["slot"] < len(order) else st["slot"]

    def _order_slots(self) -> None:
        st, s = self.s.state, self.s
        if not self.p.get("blame_order", True):
            st["order"] = list(range(6))
            return
        from .blame import describe_blame, slot_blame, slot_order
        from .generate import export_species
        species = export_species(s.candidate_export(st["incumbent"]))
        b = slot_blame(s.con, s.id, st["incumbent"], species)
        st["order"] = slot_order(b)
        s.event("blame", {"sweep": st.get("sweep", 0), "blame": b, "order": st["order"]})
        if b and b[0]["n"]:
            s.log(f"[optimize] slot order by blame: {describe_blame(b)}")

    def _syn(self):
        if getattr(self, "_synth", None) is None:
            from .synth import Synthesizer
            u = self._usage()
            # Seeded from the session id, NOT the session RNG: lazily-built
            # helpers must not consume RNG draws, or a resumed session would
            # diverge from an uninterrupted one.
            self._synth = Synthesizer(u, self.sd, self.s.row["format"],
                                      seed=stable_seed(self.s.id, "synth")) if u else False
        return self._synth or None

    def _swap_neighbours(self, sets, slot) -> list[tuple[list[dict], str]]:
        st, s = self.s.state, self.s
        if st.get("swaps_accepted", 0) >= int(self.p["max_species_swaps"]):
            return []
        syn = self._syn()
        if syn is None:
            return []
        from .constraints import Constraints
        c = Constraints.from_dict(st.get("constraints") or {})
        cur = sets[slot]["species"]
        if not c.species_allowed(cur, None) or cur in c.must_include or c.locked_fields(cur):
            return []
        from .blame import swap_candidates, threats
        tw = threats(s.con, s.id, st["incumbent"])
        allowed = lambda sp: c.species_allowed(sp, syn.base_species.get(sp))
        out = []
        for sp, score, why in swap_candidates(syn, sets, slot, tw, allowed=allowed,
                                              n=int(self.p["swap_candidates"])):
            new = [dict(x) for x in sets]
            new[slot] = syn.modal_set(sp)
            out.append((new, f"swap {cur} -> {sp} ({why})"))
        return out

    def _start_slot(self) -> bool:
        st, s = self.s.state, self.s
        inc = st["incumbent"]
        sets = self.sd.import_text(s.candidate_export(inc))
        if st["slot"] >= len(sets):
            return False
        slot = self._slot()
        from .neighbours import neighbours
        raw = neighbours(sets, slot, usage=self._usage(), sd=self.sd, fmt=s.row["format"],
                         space=self._space(), max_n=int(self.p["max_neighbours"]),
                         threshold=float(self.p["candidate_threshold"]))
        swaps = self._swap_neighbours(sets, slot)
        keys, illegal = [], 0
        cap = int(self.p["max_neighbours"]) + len(swaps)
        for new_sets, why in swaps + raw:
            if len(keys) >= cap:
                break
            if self.sd.validate(s.row["format"], new_sets):
                illegal += 1
                continue
            k = s.add_candidate(self.sd.export(new_sets), parent=inc, change=why, slot=slot)
            if k != inc and k not in keys:
                keys.append(k)
        s.event("slot", {"sweep": st["sweep"], "slot": slot, "species": sets[slot]["species"],
                         "neighbours": len(keys), "species_swaps": len(swaps),
                         "illegal_dropped": illegal})
        s.log(f"[optimize] sweep {st['sweep']+1} slot {slot+1} ({sets[slot]['species']}): "
              f"{len(keys)} legal neighbours incl. {len(swaps)} species swap(s) "
              f"({illegal} illegal dropped)")
        if not keys:
            return False
        st.update(phase="screen", neighbours=keys, screen_used=0)
        return True

    def _screen(self, workers: int) -> list[dict] | None:
        st, s = self.s.state, self.s
        neigh = st["neighbours"]
        recs = {k: s.records(k, ("screen",)) for k in neigh}
        n_of = {k: sum(r.n for r in recs[k].values()) for k in neigh}
        need_min = [k for k in neigh if n_of[k] < int(self.p["screen_min_per_cand"])]
        kw = self.obj_kw()
        if not need_min:
            pb = prob_best(recs, self.w, s.rng, draws=400, **kw)
            best = max(pb, key=pb.get)
            inc_recs = s.records(st["incumbent"])
            pg = prob_greater(recs[best], inc_recs, self.w, s.rng, draws=400, **kw)
            budget_out = st["screen_used"] >= max(
                int(self.p["screen_battles_per_slot"]),
                int(self.p.get("screen_battles_per_neighbour", 0)) * len(neigh))
            floor = float(self.p.get("challenge_min_prob", 0.0)) if budget_out else 0.0
            if (pg < float(self.p["prune_prob"]) and (budget_out or pb[best] >= 0.5)) or \
                    pg < floor:
                s.event("pruned", {"slot": self._slot(), "best": best, "p_best": pb[best],
                                   "p_beats_incumbent": pg})
                s.log(f"[optimize] slot {self._slot()+1}: no neighbour looks better "
                      f"(P(best > incumbent) = {pg:.2f}); next slot")
                self._advance()
                return None
            if pb[best] >= float(self.p["screen_stop_prob"]) or budget_out:
                inc_est = weighted_estimate(inc_recs, self.w)
                st.update(phase="challenge", challenger=best,
                          base=inc_est[0] if inc_est else 0.5, challenge_started=st["step"])
                s.event("challenge", {"slot": self._slot(), "cand": best, "p_best": pb[best],
                                      "p_beats_incumbent": pg})
                s.log(f"[optimize] slot {self._slot()+1}: challenging with "
                      f"{self._change(best)} (P(best)={pb[best]:.2f}, "
                      f"P(> incumbent)={pg:.2f})")
                return None
        jobs = []
        for _ in range(workers):
            if need_min:
                cand = need_min[len(jobs) % len(need_min)]
            else:
                cand = top_two_thompson(recs, self.w, s.rng, **kw)
            jobs += self._jobs(cand, 1, "screen")
        st["screen_used"] += sum(j["k"] for j in jobs)
        return jobs

    def _sprt(self) -> SPRT:
        c = self.p["sprt"]
        return SPRT(delta0=float(c["delta0"]), delta1=float(c["delta1"]),
                    alpha=float(c["alpha"]), beta=float(c["beta"]),
                    base=float(self.s.state.get("base", 0.5)), max_pairs=int(c["max_pairs"]))

    def challenge_counts(self) -> tuple[int, int, int]:
        st, s = self.s.state, self.s
        rows = s.con.execute(
            "SELECT pair_group, candidate_key, job_id, status FROM session_jobs "
            "WHERE session_id=? AND purpose='challenge' AND step>=? AND pair_group IS NOT NULL",
            (s.id, st.get("challenge_started", 0))).fetchall()
        groups: dict[str, dict] = {}
        for r in rows:
            groups.setdefault(r["pair_group"], {})[r["candidate_key"]] = r["job_id"]
        pairs = ca = cb = 0
        for g in groups.values():
            a, b = g.get(st["challenger"]), g.get(st["incumbent"])
            if not a or not b:
                continue
            n, x, y = pair_counts(s.job_results(a), s.job_results(b))
            pairs, ca, cb = pairs + n, ca + x, cb + y
        return pairs, ca, cb

    def _challenge(self, workers: int) -> list[dict] | None:
        st, s = self.s.state, self.s
        test = self._sprt()
        pairs, ca, cb = self.challenge_counts()
        decision = test.decide(ca, cb, pairs)
        if decision == "continue":
            jobs = []
            for _ in range(max(1, workers // 2)):
                g = uuid.uuid4().hex[:10]
                opp = s.pick_opponent(self.w)
                k = int(self.p["job_size"])
                for cand in (st["challenger"], st["incumbent"]):
                    jobs.append({"purpose": "challenge", "cand": cand, "opp": opp, "k": k,
                                 "group": g})
            return jobs
        cand, inc = st["challenger"], st["incumbent"]
        info = {"slot": self._slot(), "cand": cand, "change": self._change(cand),
                "pairs": pairs, "cand_only_wins": ca, "inc_only_wins": cb,
                "llr": round(test.llr(ca, cb), 3), "bounds": [round(test.lower, 3),
                                                              round(test.upper, 3)],
                "delta1": test.delta1, "alpha": test.alpha, "beta": test.beta}
        accepted = decision == "accept"
        if accepted and self.p["objective"] != "mean":
            # The SPRT tests the mean. For a robust objective, also require the
            # fresh challenge battles to favour the candidate on that objective.
            a = s.records(cand, ("challenge",))
            b = s.records(inc, ("challenge",))
            pg = prob_greater(a, b, self.w, s.rng, draws=1000, **self.obj_kw())
            info["objective_guard_p"] = round(pg, 3)
            if pg < float(self.p["guard_prob"]):
                accepted = False
                decision = "rejected by objective guard"
        info["decision"] = decision
        s.event("accept" if accepted else "reject", info)
        s.log(f"[optimize] {'ACCEPT' if accepted else 'reject'} {info['change']}: "
              f"{decision} after {pairs} pairs ({ca} vs {cb} discordant, "
              f"LLR {info['llr']} in {info['bounds']})")
        with s.lock:
            s.con.execute("UPDATE session_candidates SET status=? WHERE session_id=? AND key=?",
                          ("accepted" if accepted else "rejected", s.id, cand))
        if accepted:
            st["incumbent"] = cand
            st["improved"] = True
            if info["change"].startswith("swap "):
                st["swaps_accepted"] = st.get("swaps_accepted", 0) + 1
            s.save(champion_key=cand)
        self._advance()
        return None

    def _advance(self) -> None:
        st = self.s.state
        st.update(phase="slot_start", slot=st["slot"] + 1)
        st.pop("neighbours", None)
        st.pop("challenger", None)
        if st["slot"] >= 6:
            if st.get("improved") and st["sweep"] + 1 < int(self.p["sweeps"]):
                st.update(sweep=st["sweep"] + 1, slot=0, improved=False)
                self.s.log(f"[optimize] sweep {st['sweep']} improved the team; sweeping again")
                self._order_slots()
            else:
                st["phase"] = "done"

    def _change(self, key: str) -> str:
        r = self.s.con.execute("SELECT change FROM session_candidates WHERE session_id=? "
                               "AND key=?", (self.s.id, key)).fetchone()
        return r["change"] if r else key

    def _log_incumbent(self, what: str) -> None:
        est = weighted_estimate(self.s.records(self.s.state["incumbent"]), self.w)
        if est:
            self.s.log(f"[optimize] {what}: field-weighted {est[0]*100:.1f}% "
                       f"[{est[1]*100:.1f}-{est[2]*100:.1f}] n={est[3]}")

    def summary(self) -> dict:
        st = self.s.state
        inc = st.get("incumbent")
        est = weighted_estimate(self.s.records(inc), self.w) if inc else None
        return {"phase": st.get("phase"), "sweep": st.get("sweep"), "slot": st.get("slot"),
                "champion": inc, "champion_estimate": est,
                "battles": self.s.battles_played()}


class PairedMode(Mode):
    """Shared by confirm and ablate: fixed plan of paired jobs, then a verdict."""

    holdout = False
    per_opp_key = "confirm_per_opp"

    def __init__(self, s):
        super().__init__(s)
        self.opps, self.w = s.opponents(self.holdout)

    def arms(self) -> list[str]:
        raise NotImplementedError

    def plan(self, workers: int) -> list[dict] | None:
        st = self.s.state
        if st.get("phase") == "init":
            st["phase"] = "playing"
            n = int(self.p[self.per_opp_key])
            chunk = max(1, int(self.p["job_size"]) * 2)
            jobs = []
            for o in sorted(self.w):
                left = n
                while left > 0:
                    k = min(chunk, left)
                    g = uuid.uuid4().hex[:10]
                    for a in self.arms():
                        jobs.append({"purpose": self.purpose, "cand": a, "opp": o, "k": k,
                                     "group": g})
                    left -= k
            return jobs
        if st.get("phase") == "playing":
            st["phase"] = "finished"
            self.finish()
        return None


class ConfirmMode(PairedMode):
    """Champion vs original on the HOLD-OUT split, fresh battles, paired by
    opponent. The delta a user sees comes from this run only."""

    holdout = True
    purpose = "confirm"

    def arms(self):
        st = self.s.state
        # Nothing was accepted: champion == original, so there is one arm only.
        return list(dict.fromkeys([st["champion"], st["original"]]))

    def finish(self):
        s, st = self.s, self.s.state
        a, b = s.records(st["champion"]), s.records(st["original"])
        d = paired_delta(a, b, self.w) if st["champion"] != st["original"] else None
        ea, eb = weighted_estimate(a, self.w), weighted_estimate(b, self.w)
        st["result"] = {"delta": d, "champion": ea, "original": eb,
                        "hold_out_teams": len(self.w)}
        s.event("confirmation", st["result"])
        if d:
            s.log(f"[confirm] hold-out delta champion - original: {d[0]*100:+.1f} pts "
                  f"[{d[1]*100:+.1f}, {d[2]*100:+.1f}] over {len(self.w)} hold-out teams")
        elif ea:
            s.log(f"[confirm] no accepted change; original on hold-out: {ea[0]*100:.1f}% "
                  f"[{ea[1]*100:.1f}-{ea[2]*100:.1f}] n={ea[3]}")

    def summary(self):
        return {"result": self.s.state.get("result")}


class AblateMode(PairedMode):
    """Causal per-slot value: full team vs the team with one slot replaced by a
    neutral filler, paired by opponent (search split)."""

    purpose = "ablate"
    per_opp_key = "ablate_per_opp"

    def arms(self):
        return [self.s.state["full"]] + [a["key"] for a in self.s.state["ablations"]]

    def finish(self):
        s, st = self.s, self.s.state
        full = s.records(st["full"])
        out = []
        for a in st["ablations"]:
            d = paired_delta(full, s.records(a["key"]), self.w)
            out.append({"slot": a["slot"], "species": a["species"], "filler": a["filler"],
                        "value": d})
            if d:
                s.log(f"[ablate] slot {a['slot']+1} {a['species']}: worth "
                      f"{d[0]*100:+.1f} pts [{d[1]*100:+.1f}, {d[2]*100:+.1f}] vs "
                      f"{a['filler']}")
        st["result"] = out
        s.event("ablation", {"result": out})

    def summary(self):
        return {"result": self.s.state.get("result")}


MODES = {"optimize": OptimizeMode, "confirm": ConfirmMode, "ablate": AblateMode}


def _mode_class(name: str):
    if name in ("build", "novel"):
        from . import generate  # noqa: F401  (registers BuildMode / NovelMode)
    if name in ("humanize", "collect"):
        from . import humanize  # noqa: F401
    if name == "auto":
        from . import autotrain
        autotrain.register()
    return MODES[name]


# ====================================================================== helpers
def neutral_filler(cfg, sd, sets: list[dict], fmt: str, kind: str = "replacement"
                   ) -> tuple[dict, str]:
    """A filler set for ablation.

    replacement: the median-usage species among the format's top 60 that the
        team does not use, with its most common set ("replacement level");
    dead: Magikarp with Splash ("slot vs nothing", closer to 5v6).
    """
    if kind == "dead":
        return ({"name": "", "species": "Magikarp", "item": "", "ability": "Swift Swim",
                 "moves": ["Splash"], "nature": "Serious",
                 "evs": {"hp": 4, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0},
                 "ivs": {k: 31 for k in ("hp", "atk", "def", "spa", "spd", "spe")}},
                "Magikarp (Splash)")
    from . import usage as usage_mod
    from .roles import to_id
    from .usage import parse_spread
    u = usage_mod.load(fmt, int(cfg.get("meta.cutoff", 1500)), log=lambda m: None)
    have = {to_id(s["species"]).split("-")[0] for s in sets} | {to_id(s["species"]) for s in sets}
    pool = [sp for sp in u.species[:60] if to_id(sp) not in have
            and to_id(sp).split("-")[0] not in have]
    for sp in pool[len(pool) // 2:] + pool[: len(pool) // 2]:
        top = lambda key: max(u.dist(sp, key).items(), key=lambda kv: kv[1])[0] \
            if u.dist(sp, key) else ""
        nature, evs = parse_spread(top("Spreads") or "Serious:0/0/0/0/0/0")
        moves = [m for m, _ in sorted(u.dist(sp, "Moves").items(), key=lambda kv: -kv[1])[:4]]
        names = sd.names(fmt, "moves", moves)
        s = {"name": "", "species": sp,
             "item": sd.names(fmt, "items", [top("Items")]).get(top("Items")) or "",
             "ability": sd.names(fmt, "abilities", [top("Abilities")]).get(top("Abilities")) or "",
             "moves": [names[m] for m in moves if names.get(m)], "nature": nature, "evs": evs}
        tt = top("Tera Types")
        if tt and sd.names(fmt, "types", [tt]).get(tt):
            s["teraType"] = sd.names(fmt, "types", [tt])[tt]
        if not sd.validate(fmt, list(sets) + [s]):     # `sets` = the other five
            return s, f"{sp} (median-usage replacement)"
    raise RuntimeError("no legal filler found")


def start_ablation(cfg, team_export: str, kind: str = "replacement", log=print,
                   params: dict | None = None, budget_s=None) -> Session:
    from .sdtools import ShowdownTools
    fmt = cfg["battle_format"]
    with ShowdownTools(cfg) as sd:
        sets = sd.import_text(team_export)
        full = sd.export(sets)
        ablations = []
        for i, s in enumerate(sets):
            others = sets[:i] + sets[i + 1:]
            filler, label = neutral_filler(cfg, sd, others, fmt, kind)
            new = sets[:i] + [filler] + sets[i + 1:]
            if sd.validate(fmt, new):
                log(f"[ablate] slot {i+1}: filler {label} illegal with this team; skipped")
                continue
            ablations.append({"slot": i, "species": s["species"], "filler": label,
                              "export": sd.export(new)})
    sess = Session.create(cfg, "ablate", team_export=full, params=params, budget_s=budget_s,
                          state={"phase": "init"}, log=log)
    full_key = team_key(full)
    for a in ablations:
        a["key"] = sess.add_candidate(a.pop("export"), parent=full_key,
                                      change=f"slot {a['slot']+1} -> {a['filler']}",
                                      slot=a["slot"])
    sess.state.update(full=full_key, ablations=ablations)
    sess.save()
    return sess


def start_confirmation(cfg, opt_session_id: str, log=print, params: dict | None = None
                       ) -> Session:
    src = Session.open(cfg, opt_session_id, log)
    champ = src.row.get("champion_key") or src.state.get("incumbent")
    orig = src.row.get("original_key")
    if not champ or not orig:
        raise SessionError("source session has no champion/original")
    if champ == orig:
        log("[confirm] champion == original (no accepted change); confirming anyway "
            "measures the original on the hold-out set")
    from .config import Config
    c = Config(json.loads(src.row["config_json"])["cfg"], None)
    sess = Session.create(c, "confirm", team_export=src.candidate_export(orig),
                          field_id=src.row["field_id"], parent=opt_session_id,
                          params={**json.loads(src.row["config_json"])["params"],
                                  **(params or {})},
                          state={"phase": "init"}, log=log)
    ck = sess.add_candidate(src.candidate_export(champ), parent=orig, change="champion")
    sess.state.update(champion=ck, original=team_key(src.candidate_export(orig)))
    sess.save()
    return sess


def status_text(cfg, session_id: str) -> str:
    s = Session.open(cfg, session_id, log=lambda m: None)
    r, st = s.row, s.state
    L = [f"session {s.id} [{r['mode']}] status={r['status']}",
         f"  format {r['format']} | field {r['field_id']} | usage {r['usage_key']} | "
         + (f"seats {r['my_engine']} vs {r['opp_engine']} | "
            if r["mode"] not in ("humanize", "collect") else "")
         + f"epoch {r.get('epoch') or 0}",
         f"  used {float(r.get('used_s') or 0)/60:.1f} min"
         + (f" of {float(r['budget_s'])/60:.0f}" if r.get("budget_s") else "")
         + f", {s.battles_played()} battles"
         + (f" of {r['budget_battles']}" if r.get("budget_battles") else "")]
    if r["mode"] == "optimize":
        mode = OptimizeMode(s)
        inc = st.get("incumbent")
        est = weighted_estimate(s.records(inc), mode.w) if inc else None
        orig = weighted_estimate(s.records(r["original_key"]), mode.w)
        order = st.get("order") or list(range(6))
        pos = st.get("slot", 0)
        L.append(f"  phase {st.get('phase')} sweep {st.get('sweep', 0)+1} visit "
                 f"{min(pos, 5)+1}/6 (team slot {order[min(pos, 5)]+1}; most-blamed first) | "
                 f"species swaps accepted {st.get('swaps_accepted', 0)}/"
                 f"{mode.p.get('max_species_swaps', 2)}")
        if est:
            L.append(f"  best so far {inc}: field-weighted {est[0]*100:.1f}% "
                     f"[{est[1]*100:.1f}-{est[2]*100:.1f}] n={est[3]} (search split; "
                     "selection-biased, confirm on hold-out before trusting)")
            from .calibrate import sec_per_battle
            spb, src = sec_per_battle(s.con, r["my_engine"], r["opp_engine"], r["format"])
            half = (est[2] - est[1]) / 2
            if spb and half > 0.02:
                from .seqstats import battles_for_halfwidth
                need = battles_for_halfwidth(half, est[3], 0.02) - est[3]
                workers = max(1, int(s.cfg.get("batch.workers") or 1))
                L.append(f"  more time: ~{need * spb / workers / 3600:.1f} h more on the "
                         f"champion narrows its CI to ±2 pts ({src})")
        if orig and inc != r["original_key"]:
            L.append(f"  original {r['original_key']}: {orig[0]*100:.1f}% "
                     f"[{orig[1]*100:.1f}-{orig[2]*100:.1f}] n={orig[3]}")
        L.append("  accepted changes:")
        for e in s.con.execute("SELECT payload_json FROM session_events WHERE session_id=? "
                               "AND kind='accept' ORDER BY id", (s.id,)):
            p = json.loads(e["payload_json"])
            L.append(f"    + {p['change']}  ({p['pairs']} pairs, {p['cand_only_wins']}:"
                     f"{p['inc_only_wins']} discordant, LLR {p['llr']})")
        nrej = s.con.execute("SELECT COUNT(*) FROM session_events WHERE session_id=? AND "
                             "kind IN ('reject','pruned')", (s.id,)).fetchone()[0]
        L.append(f"  rejected / pruned decisions: {nrej}")
        alloc = s.con.execute(
            "SELECT j.purpose p, COUNT(b.battle_id) n FROM session_jobs j LEFT JOIN battles b "
            "ON b.job_id=j.job_id WHERE j.session_id=? GROUP BY j.purpose", (s.id,)).fetchall()
        L.append("  battles by purpose: " + ", ".join(f"{a['p']} {a['n']}" for a in alloc))
    elif r["mode"] in ("build", "novel"):
        L.extend(_generate_status(s))
    elif r["mode"] == "humanize":
        from .humanize import status_lines
        L.extend(status_lines(s))
    elif r["mode"] == "collect":
        pool = st.get("pool") or {}
        L.append(f"  collecting game-plan data for team {st.get('team')}: my seat "
                 f"{st.get('pilot')} vs pool {pool.get('ident', r['opp_engine'])}, whole field")
        L.append("  build the plan afterwards:  python pokelab.py plan")
    else:
        L.append(f"  result: {json.dumps(st.get('result'), default=str)}")
    for d in s.drift():
        L.append(f"  [drift] {d}")
    return "\n".join(L)


def _generate_status(s: "Session") -> list[str]:
    from .generate import _mode_for
    mode = _mode_for(s)
    st = s.state
    L = [f"  phase {st.get('phase')} | generation {st.get('gen', 0)} | "
         f"{len(st.get('meta', {}))} team(s) evaluated | archive {len(st.get('archive', {}))} niche(s)"]
    cons = st.get("constraints") or {}
    if cons:
        from .constraints import Constraints
        L.append(f"  constraints: {Constraints.from_dict(cons).describe()}")
    rho = st.get("rho") or {}
    if rho:
        parts = []
        if "prefilter_t1" in rho:
            parts.append(f"prefilter vs t1 rho={rho['prefilter_t1']} "
                         f"90% CI {rho.get('prefilter_t1_ci')} (n={rho['n_prefilter_t1']})")
        if "t1_t2" in rho:
            parts.append(f"t1 vs t2 rho={rho['t1_t2']} 90% CI {rho.get('t1_t2_ci')} "
                         f"(n={rho['n_t1_t2']})")
        L.append("  fidelity: " + "; ".join(parts))
    fr = st.get("final_result")
    if fr:
        L.append("  final teams (CIs from fresh battles only, not the ones that selected them):")
        for i, t in enumerate(fr, 1):
            e = t["estimate"]
            sp = ", ".join(mode._species(t["key"]))
            ci = (f"{e[0]*100:.1f}% [{e[1]*100:.1f}-{e[2]*100:.1f}] n={e[3]}" if e else "no data")
            L.append(f"   {i}. {t['key']}  {ci}  niche {'/'.join(t['niche'])}")
            L.append(f"      {sp}")
            if s.row["mode"] == "novel":
                L.append(f"      ladder-expectedness {t['expected']:.3f} (geo-mean usage)")
        L.append(f"  export a team:  python pokelab.py export {s.id} --key <key> --out team.txt")
    else:
        arch = st.get("archive") or {}
        if arch:
            L.append("  archive (cheap-tier objective, selection-biased):")
            for niche, k in sorted(arch.items(), key=lambda kv: -mode.fitness(kv[1]))[:8]:
                L.append(f"    {niche:28s} {k}  {mode.fitness(k)*100:.1f}")
    alloc = s.con.execute(
        "SELECT j.purpose p, COUNT(b.battle_id) n FROM session_jobs j LEFT JOIN battles b "
        "ON b.job_id=j.job_id WHERE j.session_id=? GROUP BY j.purpose", (s.id,)).fetchall()
    L.append("  battles by tier: " + ", ".join(f"{a['p']} {a['n']}" for a in alloc))
    return L
