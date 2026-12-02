"""Batch runner: matchup matrix, sharded, resumable, cancellable."""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import db, teams as teamlib
from .engines import SeatSpec, engine_available, make_seat

ROOT = Path(__file__).resolve().parent.parent


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Cancelled(Exception):
    pass


class BatchRunner:
    """Drives the whole matchup matrix. Thread-based so the UI stays responsive."""

    def __init__(self, cfg, log=print, on_progress=None):
        self.cfg = cfg
        self.log = log
        self.on_progress = on_progress or (lambda *_: None)
        self.stop_flag = threading.Event()
        self.con = db.connect(cfg.path_of("storage.db"))
        self.run_id = cfg.run_id
        self.started = 0.0
        self._seats: list = []
        self.recorder = None

        from .preflight import check_run, report
        problems = check_run(cfg, log=log)
        if not report(problems, log=log):
            raise RuntimeError(
                "preflight failed — see the messages above. Nothing was run.")

        self.mine = teamlib.load_team(cfg.path_of("teams.mine"), name="mine")
        metas = teamlib.load_dir(cfg.path_of("teams.meta_dir"), "meta")
        inc = cfg.get("teams.meta_include") or []
        exc = cfg.get("teams.meta_exclude") or []
        if inc:
            metas = [t for t in metas if t.path.stem in inc]
        self.metas = [t for t in metas if t.path.stem not in exc]
        if not self.metas:
            raise RuntimeError("no meta teams found — add teams or generate a library first")
        self.holdout = set(cfg.get("teams.holdout") or [])

    # ---------- planning -------------------------------------------------
    def plan(self) -> tuple[int, int]:
        c = self.cfg
        n = int(c.get("batch.battles_per_matchup"))
        shard = max(1, int(c.get("batch.shard_size")))
        self.con.execute(
            "INSERT OR IGNORE INTO runs (run_id,run_name,started_at,finished_at,"
            "battle_format,my_engine,opp_engine,my_team_id,my_team_name,config_hash,"
            "config_json,git_sha,notes,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (self.run_id, c["run_name"], _now(), None, c["battle_format"],
             c.get("engines.my_seat"), c.get("engines.opp_seat"),
             self.mine.team_id, self.mine.name, c.hash,
             json.dumps(c.raw, default=str), c.git_sha, c.get("notes", ""), "running"))
        for t in self.metas:
            mid = t.path.stem
            self.con.execute(
                "INSERT OR IGNORE INTO matchups VALUES (?,?,?,?,?,?)",
                (self.run_id, mid, t.team_id, t.name, n, int(mid in self.holdout)))
            for s, start in enumerate(range(0, n, shard)):
                self.con.execute(
                    "INSERT OR IGNORE INTO work (run_id,matchup_id,shard,target) "
                    "VALUES (?,?,?,?)",
                    (self.run_id, mid, s, min(shard, n - start)))
        return db.progress(self.con, self.run_id)

    def pending(self) -> list[tuple[str, int, int]]:
        rows = self.con.execute(
            "SELECT matchup_id, shard, target-completed AS todo FROM work "
            "WHERE run_id=? AND status!='done' AND target>completed "
            "ORDER BY attempts, matchup_id, shard", (self.run_id,)).fetchall()
        return [(r["matchup_id"], r["shard"], r["todo"]) for r in rows]

    # ---------- execution ------------------------------------------------
    def run(self) -> dict:
        self.plan()
        todo = self.pending()
        total_todo = sum(t[2] for t in todo)
        if not total_todo:
            self.log("nothing to do — this run is already complete")
            return {"done": 0, "skipped": True}

        done_before, total = db.progress(self.con, self.run_id)
        self.log(f"run {self.run_id}: {total_todo} battles to play "
                 f"({done_before}/{total} already done)")
        warn = teamlib.mechanic_warning(self.cfg["battle_format"])
        if warn:
            self.log(f"[warn] {self.cfg['battle_format']}: neither engine implements "
                     f"{warn}. Results are indicative only.")

        # Spectate every battle so telemetry works regardless of engine.
        try:
            from .recorder import BattleRecorder
            self.recorder = BattleRecorder(
                self.cfg.websocket, self.cfg.path_of("storage.battlelogs"),
                self.cfg["battle_format"], log=self.log)
            self.recorder.start()
        except Exception as exc:
            self.log(f"[recorder] unavailable ({exc}); win/loss only")
            self.recorder = None

        self.started = time.time()
        completed = 0
        for matchup, shard, k in todo:
            if self.stop_flag.is_set():
                self.log("stopped by user")
                break
            try:
                got = self._play_shard(matchup, shard, k)
                completed += got
            except Cancelled:
                self.log("stopped by user")
                break
            except Exception as exc:
                self.con.execute(
                    "UPDATE work SET status='failed', last_error=? "
                    "WHERE run_id=? AND matchup_id=? AND shard=?",
                    (repr(exc)[:500], self.run_id, matchup, shard))
                self.log(f"[fail] {matchup}#{shard}: {exc}")
            self._emit_progress()

        if self.recorder is not None:
            try:
                self.recorder.stop()
                self.log(f"[recorder] captured {self.recorder.saved} battle log(s)")
            except Exception:
                pass

        status = "done" if not self.pending() else "paused"
        self.con.execute("UPDATE runs SET finished_at=?, status=? WHERE run_id=?",
                         (_now(), status, self.run_id))
        s = db.run_summary(self.con, self.run_id)
        self.log(f"run {status}: {s['n']} battles, win rate {s['wr']*100:.1f}%")
        return {"done": completed, "status": status, **s}

    def _emit_progress(self) -> None:
        done, total = db.progress(self.con, self.run_id)
        elapsed = max(time.time() - self.started, 1e-6)
        rate = done / elapsed if done else 0.0
        eta = (total - done) / rate if rate > 0 else 0.0
        s = db.run_summary(self.con, self.run_id)
        self.on_progress({"done": done, "total": total, "rate_per_s": rate,
                          "eta_s": eta, "wr": s["wr"], "n": s["n"]})

    # ---------- one shard ------------------------------------------------
    def _play_shard(self, matchup: str, shard: int, k: int) -> int:
        cfg = self.cfg
        opp_team = next(t for t in self.metas if t.path.stem == matchup)
        self.con.execute(
            "UPDATE work SET status='running', attempts=attempts+1 "
            "WHERE run_id=? AND matchup_id=? AND shard=?", (self.run_id, matchup, shard))

        my_engine = cfg.get("engines.my_seat")
        opp_engine = cfg.get("engines.opp_seat")
        before = self._count_logs()

        if my_engine == "scripted" and opp_engine == "scripted":
            got = self._play_scripted(opp_team, k)
        else:
            got = self._play_external(matchup, opp_team, k, my_engine, opp_engine, before)

        self.con.execute(
            "UPDATE work SET completed=MIN(target, completed+?), "
            "status=CASE WHEN completed+?>=target THEN 'done' ELSE 'pending' END "
            "WHERE run_id=? AND matchup_id=? AND shard=?",
            (got, got, self.run_id, matchup, shard))
        return got

    def _play_scripted(self, opp_team, k: int) -> int:
        """Both seats in-process via poke-env. Fast path, no subprocesses."""
        import asyncio

        from .scripted import run_scripted_batch
        rows = asyncio.run(run_scripted_batch(
            self.cfg, self.mine, opp_team, k, self.stop_flag, self.log))
        n = 0
        for r in rows:
            cur = self.con.execute(
                "INSERT OR IGNORE INTO battles (battle_id,run_id,matchup_id,won,turns,"
                "my_remaining,opp_remaining,end_reason,duration_s,my_username,"
                "created_at,ingested) VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
                (r["battle_id"], self.run_id, opp_team.path.stem, r["won"], r["turns"],
                 r["my_remaining"], r["opp_remaining"], r["end_reason"],
                 r["duration_s"], r["my_username"], _now()))
            n += cur.rowcount
        return n

    def _play_external(self, matchup, opp_team, k, my_engine, opp_engine, before) -> int:
        """One or both seats are subprocess engines; pair them by challenge."""
        cfg = self.cfg
        uid = uuid.uuid4().hex[:6]
        fmt = cfg["battle_format"]
        log_dir = ROOT / "data" / "worker_logs"
        my_name, opp_name = f"me{uid}", f"op{uid}"

        for eng in {my_engine, opp_engine} - {"scripted"}:
            ok, why = engine_available(eng, cfg)
            if not ok:
                raise RuntimeError(f"engine {eng} unavailable: {why}")

        seats = []
        # Acceptor first so it is listening before the challenge lands.
        opp_spec = SeatSpec(opp_name, opp_team.export, opp_team.path, k, fmt, "acceptor")
        my_spec = SeatSpec(my_name, self.mine.export, self.mine.path, k, fmt,
                           "challenger", opponent=opp_name)
        for uname, is_me in ((my_name, 1), (opp_name, 0)):
            self.con.execute(
                "INSERT OR REPLACE INTO seat_map VALUES (?,?,?,?,?,?)",
                (uname, self.run_id, matchup, 0, is_me, _now()))
        try:
            if opp_engine != "scripted":
                s = make_seat(opp_engine, cfg, opp_spec, log_dir, self.log)
                s.start(); seats.append(s)
            if my_engine != "scripted":
                s = make_seat(my_engine, cfg, my_spec, log_dir, self.log)
                s.start(); seats.append(s)

            deadline = time.time() + cfg.get("batch.timeout_per_battle_s", 300) * k
            stall_since = time.time()
            last_seen = 0
            while True:
                if self.stop_flag.is_set():
                    raise Cancelled()

                # Progress comes from the workers' own logs. Server-side battle
                # logs are not written on every Showdown config, so relying on
                # them made completed battles invisible.
                seen = 0
                for st in seats:
                    seen = max(seen, len(st.battle_results(my_name)))
                if seen > last_seen:
                    last_seen, stall_since = seen, time.time()
                    self._emit_progress()

                # A worker that finished its --run-count exits 0. That is
                # SUCCESS, not death.
                exited = [st for st in seats if not st.alive()]
                crashed = [st for st in exited if not st.finished_ok()]
                if crashed:
                    raise RuntimeError(
                        f"worker exited with code {crashed[0].exit_code()}:\n"
                        f"{crashed[0].tail(15)}")
                if exited and len(exited) == len(seats):
                    break                      # everyone finished cleanly
                if seen >= k:
                    break
                if time.time() > deadline or time.time() - stall_since > 900:
                    raise TimeoutError(
                        f"{matchup}: only {seen}/{k} battles finished")
                time.sleep(1.5)

            # Record from whichever worker log has results.
            results: list[int] = []
            for st in seats:
                r = st.battle_results(my_name)
                if len(r) > len(results):
                    results = r
        finally:
            for s in seats:
                s.stop()
        return self._record_results(matchup, my_name, results, before)

    # ---------- log bookkeeping -------------------------------------------
    def _logs_root(self) -> Path:
        return self.cfg.path_of("server.ps_root") / "logs"

    def _count_logs(self) -> int:
        root = self._logs_root()
        if not root.exists():
            return 0
        return sum(1 for _ in root.rglob(f"battle-{self.cfg['battle_format']}-*.log.json"))

    def _record_results(self, matchup: str, my_username: str,
                        results: list[int], before: int) -> int:
        """Persist win/loss parsed from the engine's own log.

        Battle tags are synthetic here because no server log exists to name
        them; win rates are exact, per-Pokemon telemetry needs server logs
        (see `python pokelab.py --probe-logs`).
        """
        n = 0
        for i, won in enumerate(results):
            bid = f"{self.run_id}:{matchup}:{my_username}:{i}"
            cur = self.con.execute(
                "INSERT OR IGNORE INTO battles (battle_id,run_id,matchup_id,won,"
                "turns,end_reason,my_username,created_at,ingested) "
                "VALUES (?,?,?,?,NULL,'win',?,?,1)",
                (bid, self.run_id, matchup, int(won), my_username, _now()))
            n += cur.rowcount
        # Prefer richer server-log data when it happens to exist.
        n += self._register_logs(matchup, my_username, max(len(results), 0))
        return n if n else len(results)

    def _register_logs(self, matchup: str, my_username: str, k: int) -> int:
        root = self._logs_root()
        if not root.exists():
            return 0
        files = sorted(root.rglob(f"battle-{self.cfg['battle_format']}-*.log.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:k * 2]
        n = 0
        for p in files:
            if n >= k:
                break
            tag = p.name.replace(".log.json", "")
            cur = self.con.execute(
                "INSERT OR IGNORE INTO battles (battle_id,run_id,matchup_id,won,turns,"
                "end_reason,my_username,log_path,created_at,ingested) "
                "VALUES (?,?,?,NULL,NULL,'pending',?,?,?,0)",
                (tag, self.run_id, matchup, my_username, str(p), _now()))
            n += cur.rowcount
        return n

    def stop(self) -> None:
        self.stop_flag.set()
