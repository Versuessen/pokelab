"""Batch runner: matchup matrix -> sharded, resumable, parallel work queue.

One code path for every seat combination:

    acceptor (opponent seat) starts  ->  server confirms it is online
    challenger (my seat) starts      ->  challenges the acceptor by name
    Showdown writes one log per battle  ->  ONE battles row per log

Results come from the server's battle logs (see battlelog.py), never from
three overlapping sources. A shard's `completed` count is the number of NEW
battle rows it produced, so a resumed or retried shard can neither lose nor
double-count battles.

Shards run in parallel up to `batch.workers`, each with its own pair of
uniquely named seats.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from . import db, teams as teamlib
from .battlelog import ServerLogWatcher
from .engines import EngineError, SeatSpec, engine_available, make_seat
from .presence import wait_online

ROOT = Path(__file__).resolve().parent.parent


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Cancelled(Exception):
    pass


class BatchRunner:
    """Drives the matchup matrix. Thread-based so the UI stays responsive."""

    def __init__(self, cfg, log=print, on_progress=None, kind: str = "batch",
                 skip_preflight: bool = False, mine=None, metas=None,
                 jobs_only: bool = False):
        self.cfg = cfg
        self.log = log
        self.on_progress = on_progress or (lambda *_: None)
        self.stop_flag = threading.Event()
        self.con = db.connect(cfg.path_of("storage.db"))
        self.db_lock = threading.Lock()
        self.run_id = cfg.run_id
        self.kind = kind
        self.started = 0.0
        self.mem_peak: dict[str, float] = {}      # engine/role -> peak RSS MB
        self.mem_total_peak = 0.0
        self._live_seats: set = set()
        self._seat_lock = threading.Lock()
        self._sampler_stop = threading.Event()
        self.used_fallback = False

        self.watcher = None
        if jobs_only:
            # Used by sessions (session.py): no matchup matrix, the caller
            # hands over (my team, opponent team, k) jobs via play_job().
            self.mine, self.metas, self.field, self.weights = None, [], None, {}
            self.holdout = set()
            self.my_engine = cfg.get("engines.my_seat")
            self.opp_engine = cfg.get("engines.opp_seat")
            return
        if not skip_preflight:
            from .preflight import check_run, report
            problems = check_run(cfg, log=log)
            if not report(problems, log=log):
                raise RuntimeError("preflight failed - see the messages above. Nothing was run.")

        self.mine = mine or teamlib.load_team(cfg.path_of("teams.mine"), name="mine")
        self.field = None
        self.weights: dict[str, tuple[float, str, str]] = {}
        if metas is None and cfg.get("teams.field"):
            from . import field as fieldmod
            self.field = fieldmod.load(cfg, cfg.get("teams.field"))
            hold = bool(cfg.get("teams.use_holdout"))
            metas = []
            for t in self.field.split(hold):
                tt = teamlib.load_team(t.path, f"field/{Path(t.path).stem}")
                metas.append(tt)
                self.weights[tt.path.stem] = (t.weight, t.archetype, t.source)
            log(f"field {self.field.field_id}: {len(metas)} "
                f"{'hold-out' if hold else 'search'} teams")
        if metas is None:
            metas = teamlib.load_dir(cfg.path_of("teams.meta_dir"), "meta")
            inc = cfg.get("teams.meta_include") or []
            exc = cfg.get("teams.meta_exclude") or []
            if inc:
                metas = [t for t in metas if t.path.stem in inc]
            metas = [t for t in metas if t.path.stem not in exc]
        self.metas = metas
        if not self.metas:
            raise RuntimeError("no meta teams found - add teams or generate a library first")
        self.holdout = set(cfg.get("teams.holdout") or [])
        self.my_engine = cfg.get("engines.my_seat")
        self.opp_engine = cfg.get("engines.opp_seat")

    # ---------- planning -------------------------------------------------
    def plan(self) -> tuple[int, int]:
        c = self.cfg
        n = int(c.get("batch.battles_per_matchup"))
        shard = max(1, int(c.get("batch.shard_size")))
        from .showdown import commit
        with self.db_lock:
            self.con.execute(
                "INSERT OR IGNORE INTO runs (run_id,run_name,started_at,finished_at,"
                "battle_format,my_engine,opp_engine,my_team_id,my_team_name,config_hash,"
                "config_json,git_sha,notes,status,kind,ps_commit) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (self.run_id, c["run_name"], _now(), None, c["battle_format"],
                 self.my_engine, self.opp_engine, self.mine.team_id, self.mine.name, c.hash,
                 json.dumps(c.raw, default=str), c.git_sha, c.get("notes", ""), "running",
                 self.kind, commit(c.path_of("server.ps_root"))))
            if self.field is not None:
                self.con.execute("UPDATE runs SET field_id=? WHERE run_id=?",
                                 (self.field.field_id, self.run_id))
            for t in self.metas:
                mid = t.path.stem
                w, arch, src = self.weights.get(mid, (None, None, None))
                self.con.execute(
                    "INSERT OR IGNORE INTO matchups (run_id, matchup_id, opp_team_id, "
                    "opp_team_name, target_battles, is_holdout, weight, archetype, source) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (self.run_id, mid, t.team_id, t.name, n,
                     int(mid in self.holdout or bool(self.cfg.get("teams.use_holdout"))),
                     w, arch, src))
                for s, start in enumerate(range(0, n, shard)):
                    self.con.execute(
                        "INSERT OR IGNORE INTO work (run_id,matchup_id,shard,target) "
                        "VALUES (?,?,?,?)", (self.run_id, mid, s, min(shard, n - start)))
            return db.progress(self.con, self.run_id)

    def pending(self) -> list[tuple[str, int, int]]:
        rows = self.con.execute(
            "SELECT matchup_id, shard, target-completed AS todo FROM work "
            "WHERE run_id=? AND target>completed "
            "ORDER BY attempts, matchup_id, shard", (self.run_id,)).fetchall()
        return [(r["matchup_id"], r["shard"], r["todo"]) for r in rows]

    # ---------- execution ------------------------------------------------
    def run(self) -> dict:
        self.plan()
        todo = self.pending()
        total_todo = sum(t[2] for t in todo)
        if not total_todo:
            self.log("nothing to do - this run is already complete")
            return {"done": 0, "skipped": True, "status": "done",
                    **db.run_summary(self.con, self.run_id)}

        for eng in {self.my_engine, self.opp_engine}:
            ok, why = engine_available(eng, self.cfg)
            if not ok:
                raise RuntimeError(f"engine {eng} unavailable: {why}")

        done_before, total = db.progress(self.con, self.run_id)
        workers = max(1, int(self.cfg.get("batch.workers") or 1))
        self.log(f"run {self.run_id}: {total_todo} battles to play "
                 f"({done_before}/{total} already done), {workers} worker(s), "
                 f"{self.my_engine} vs {self.opp_engine}")
        for line in self._mechanic_warnings():
            self.log(f"[warn] {line}")

        self.ensure_watcher()
        self.started = time.time()
        completed = 0
        mem_thread = threading.Thread(target=self._sample_memory, daemon=True)
        mem_thread.start()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {}
            for matchup, shard, k in todo:
                futs[pool.submit(self._run_shard, matchup, shard, k)] = (matchup, shard)
            for fut in as_completed(futs):
                matchup, shard = futs[fut]
                try:
                    completed += fut.result()
                except Cancelled:
                    pass
                except Exception as exc:
                    import traceback
                    tb = traceback.format_exception(exc)[-3:]
                    self.log(f"[fail] {matchup}#{shard}: {exc}")
                    self.log("[fail]   " + "".join(tb).strip().replace("\n", "\n[fail]   "))
                self._emit_progress()
        self._sampler_stop.set()

        status = "done" if not self.pending() else "paused"
        with self.db_lock:
            self.con.execute("UPDATE runs SET finished_at=?, status=? WHERE run_id=?",
                             (_now(), status, self.run_id))
        s = db.run_summary(self.con, self.run_id)
        self.log(f"run {status}: {s['n']} battles, win rate {s['wr']*100:.1f}%")
        return {"done": completed, "status": status, "seconds": time.time() - self.started, **s}

    def ensure_watcher(self, since: float | None = None) -> ServerLogWatcher:
        if self.watcher is None:
            self.watcher = ServerLogWatcher.for_cfg(self.cfg, since=since)
        return self.watcher

    def play_job(self, mine, opp_team, k: int, run_id: str, matchup: str,
                 job_id: str, shard: int = 0, my_engine: str | None = None,
                 opp_engine: str | None = None) -> tuple[int, BaseException | None]:
        """Play k battles of `mine` vs `opp_team`; record them under run_id/job_id.

        Engines may differ per job (multi-fidelity tiers)."""
        self.ensure_watcher()
        if not self.started:
            self.started = time.time()
        return self._play_pair(matchup, shard, k, mine=mine, opp_team=opp_team,
                               run_id=run_id, job_id=job_id, my_engine=my_engine,
                               opp_engine=opp_engine)

    def _mechanic_warnings(self) -> list[str]:
        try:
            from .capabilities import run_warnings
            return run_warnings(self.cfg, self.con,
                                [self.my_engine, self.opp_engine])
        except Exception as exc:
            return [f"could not check engine capabilities: {exc}"]

    def _emit_progress(self) -> None:
        with self.db_lock:          # shared connection: never use it unlocked from threads
            done, total = db.progress(self.con, self.run_id)
            s = db.run_summary(self.con, self.run_id)
        elapsed = max(time.time() - self.started, 1e-6)
        rate = done / elapsed if done else 0.0
        eta = (total - done) / rate if rate > 0 else 0.0
        self.on_progress({"done": done, "total": total, "rate_per_s": rate,
                          "eta_s": eta, "wr": s["wr"], "n": s["n"],
                          "rss_total_mb": self.mem_total_peak})

    def _sample_memory(self) -> None:
        """Track peak RSS per engine seat and in total, for calibration/UI."""
        import os
        from .engines import proc_tree_rss_mb
        while not self._sampler_stop.is_set():
            with self._seat_lock:
                seats = list(self._live_seats)
            total = proc_tree_rss_mb(os.getpid()) or 0.0
            for role, seat in seats:
                r = seat.rss_mb()
                if r:
                    key = f"{seat.engine}:{role}"
                    self.mem_peak[key] = max(self.mem_peak.get(key, 0.0), r)
            # Subprocess seats are children of this process, so the tree RSS
            # already includes them.
            self.mem_total_peak = max(self.mem_total_peak, total)
            self._sampler_stop.wait(1.0)

    # ---------- one shard ------------------------------------------------
    def _run_shard(self, matchup: str, shard: int, k: int) -> int:
        if self.stop_flag.is_set():
            raise Cancelled()
        with self.db_lock:
            self.con.execute(
                "UPDATE work SET status='running', attempts=attempts+1 "
                "WHERE run_id=? AND matchup_id=? AND shard=?", (self.run_id, matchup, shard))
        # Battles that finished before a crash/stop are still recorded: they
        # are real games, and replaying them would bias nothing but waste time.
        got, exc = self._play_pair(matchup, shard, k)
        err = None if exc is None or isinstance(exc, Cancelled) else repr(exc)[:500]
        with self.db_lock:
            self.con.execute(
                "UPDATE work SET completed=MIN(target, completed+?), "
                "status=CASE WHEN completed+?>=target THEN 'done' "
                "            WHEN ? IS NOT NULL THEN 'failed' ELSE 'pending' END, "
                "last_error=COALESCE(?, last_error) "
                "WHERE run_id=? AND matchup_id=? AND shard=?",
                (got, got, err, err, self.run_id, matchup, shard))
        if exc is not None:
            raise exc
        return got

    def _play_pair(self, matchup: str, shard: int, k: int, mine=None, opp_team=None,
                   run_id: str | None = None, job_id: str | None = None,
                   my_engine: str | None = None, opp_engine: str | None = None
                   ) -> tuple[int, BaseException | None]:
        cfg = self.cfg
        my_engine = my_engine or self.my_engine
        opp_engine = opp_engine or self.opp_engine
        mine = mine or self.mine
        run_id = run_id or self.run_id
        opp_team = opp_team or next(t for t in self.metas if t.path.stem == matchup)
        uid = uuid.uuid4().hex[:8]
        # Showdown names: <=18 chars. Unique per shard attempt, so a pair can
        # only ever match its own battles in the server logs.
        my_name, opp_name = f"pl{uid}m", f"pl{uid}o"
        fmt = cfg["battle_format"]
        log_dir = ROOT / "data" / "worker_logs"
        with self.db_lock:
            for uname, is_me, eng in ((my_name, 1, my_engine), (opp_name, 0, opp_engine)):
                self.con.execute(
                    "INSERT OR REPLACE INTO seat_map (username,run_id,matchup_id,shard,"
                    "is_me,created_at,engine,job_id,peer) VALUES (?,?,?,?,?,?,?,?,?)",
                    (uname, run_id, matchup, shard, is_me, _now(), eng, job_id,
                     opp_name if is_me else my_name))

        opp = make_seat(opp_engine, cfg,
                        SeatSpec(opp_name, opp_team.export, fmt, k, "acceptor", my_name),
                        log_dir, self.log)
        me = make_seat(my_engine, cfg,
                       SeatSpec(my_name, mine.export, fmt, k, "challenger", opp_name),
                       log_dir, self.log)
        seats = [("opp", opp), ("my", me)]
        error: BaseException | None = None
        try:
            # 1) acceptor first, and wait until the SERVER sees it online
            self._track(("opp", opp))
            opp.start()
            if not wait_online(cfg.websocket, opp_name, timeout=opp.ready_timeout,
                               should_stop=lambda: self.stop_flag.is_set() or not opp.alive()):
                if self.stop_flag.is_set():
                    raise Cancelled()
                raise EngineError(f"{opp_engine} acceptor {opp_name} never came online. "
                                  f"{opp.failure()}")
            # 2) challenger
            self._track(("my", me))
            me.start()
            self._wait_for_battles(me, opp, my_name, opp_name, k, matchup)
        except BaseException as exc:          # includes Cancelled
            error = exc
        finally:
            for _, s in seats:
                try:
                    s.stop()
                except Exception:
                    pass
                self._untrack(s)
        return self._record(matchup, shard, my_name, opp_name, me, opp_team,
                            mine=mine, run_id=run_id, job_id=job_id,
                            engines=(my_engine, opp_engine)), error

    def _track(self, item) -> None:
        with self._seat_lock:
            self._live_seats.add(item)

    def _untrack(self, seat) -> None:
        with self._seat_lock:
            self._live_seats = {x for x in self._live_seats if x[1] is not seat}

    def _wait_for_battles(self, me, opp, my_name, opp_name, k, matchup) -> None:
        cfg = self.cfg
        per_battle = float(cfg.get("batch.timeout_per_battle_s", 300))
        stall_limit = float(cfg.get("batch.stall_timeout_s", 0)) or max(per_battle, 120.0)
        startup = max(me.ready_timeout, opp.ready_timeout)
        deadline = time.time() + startup + per_battle * k
        last_seen, stall_since = 0, time.time() + startup
        while True:
            if self.stop_flag.is_set():
                raise Cancelled()
            self.watcher.scan()
            seen = len(self.watcher.battles_between(my_name, opp_name))
            seen = max(seen, len(me.own_results())) if not self.watcher.any_logs_seen() else seen
            if seen > last_seen:
                last_seen, stall_since = seen, time.time()
                self._emit_progress()
            if seen >= k:
                return
            for s in (me, opp):
                if not s.alive() and not s.finished_ok():
                    raise EngineError(f"{s.engine} seat {s.spec.username} failed: "
                                      f"{s.failure() or 'stopped unexpectedly'}")
            if not me.alive() and not opp.alive():
                return                       # both finished cleanly
            now = time.time()
            if now > deadline:
                raise TimeoutError(f"{matchup}: only {seen}/{k} battles in the time limit")
            if now - stall_since > stall_limit:
                raise TimeoutError(f"{matchup}: no battle finished for {stall_limit:.0f}s "
                                   f"({seen}/{k} done)")
            time.sleep(0.5)

    def _record(self, matchup, shard, my_name, opp_name, me, opp_team, mine=None,
                run_id: str | None = None, job_id: str | None = None,
                engines: tuple[str, str] | None = None) -> int:
        """Persist the pair's battles. Server logs first; engine stdout only as fallback."""
        # The server writes a log just after |win|. The engine's own count (when
        # it has one) tells us how many logs to wait for, briefly.
        expected = len(me.own_results())
        battles = []
        for _ in range(20):
            self.watcher.scan()
            battles = self.watcher.battles_between(my_name, opp_name)
            if len(battles) >= expected:
                break
            time.sleep(0.5)

        from .telemetry import record_server_battle
        mine = mine or self.mine
        run_id = run_id or self.run_id
        my_eng, opp_eng = engines or (self.my_engine, self.opp_engine)
        n = 0
        with self.db_lock:
            if battles:
                for b in battles:
                    n += record_server_battle(
                        self.con, b, run_id=run_id, matchup_id=matchup,
                        my_username=my_name, my_engine=my_eng,
                        opp_engine=opp_eng, my_team_id=mine.team_id,
                        opp_team_id=opp_team.team_id, shard=shard, job_id=job_id)
                return n
            results = me.own_results()
            if results:
                if not self.used_fallback:
                    self.log("[warn] the server is not writing battle logs; recording "
                             "win/loss from the engine's own output (no per-Pokemon "
                             "telemetry). Fix: exports.logchallenges = true in "
                             "Showdown's config/config.js, then restart the server.")
                    self.used_fallback = True
                for i, won in enumerate(results):
                    cur = self.con.execute(
                        "INSERT OR IGNORE INTO battles (battle_id,run_id,matchup_id,won,"
                        "end_reason,my_username,created_at,ingested,source,my_engine,"
                        "opp_engine,my_team_id,opp_team_id,shard,format,job_id) "
                        "VALUES (?,?,?,?,?,?,?,1,'worker_log',?,?,?,?,?,?,?)",
                        (f"{my_name}:{i}", run_id, matchup, int(won),
                         "win" if won else "loss", my_name, _now(), my_eng,
                         opp_eng, mine.team_id, opp_team.team_id, shard,
                         self.cfg["battle_format"], job_id))
                    n += cur.rowcount
        return n

    def record_remote(self, battles: list[dict], my_name: str, *, mine, opp_team, run_id: str,
                      matchup: str, job_id: str, engines: tuple[str, str], host: str) -> int:
        """Record battles a helper PC played (its simulator's log JSON), exactly
        like local ones."""
        from pathlib import Path as _P
        from .battlelog import from_dict
        from .telemetry import record_server_battle
        n = 0
        with self.db_lock:
            for d in battles:
                b = from_dict(d, _P(f"helper/{host}/{d.get('roomid', '')}"))
                if b is None:
                    continue
                n += record_server_battle(
                    self.con, b, run_id=run_id, matchup_id=matchup, my_username=my_name,
                    my_engine=engines[0], opp_engine=engines[1], my_team_id=mine.team_id,
                    opp_team_id=opp_team.team_id, shard=0, job_id=job_id)
            self.con.commit()
        return n

    def stop(self) -> None:
        self.stop_flag.set()
