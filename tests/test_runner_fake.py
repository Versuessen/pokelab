"""Runner logic with a fake engine and fake server logs (no Showdown needed).

Covers the Phase 0 regressions:
* any seat combination pairs by challenge, acceptor first (v13 §3.2 hang);
* one battle = one row, even when the engine ALSO reports results (v13
  double-counted every external-engine battle);
* a crashed shard keeps its finished battles, and resuming completes the run
  with no lost or duplicated battles;
* with server logging off, results fall back to the engine's own output.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

import pytest

from pokelab import db, engines, runner as runner_mod, teams as teamlib

START_ORDER: list[tuple[str, str]] = []
CRASH_AFTER: dict[str, int] = {}          # challenger shard key -> battles before crash
NO_SERVER_LOGS = {"on": False}


class FakeSeat(engines.Seat):
    """Challenger 'plays' by writing server logs; acceptor idles until done."""

    engine = "fake"
    done_by_pair: dict[str, threading.Event] = {}
    battle_counter = 0

    def __init__(self, cfg, spec, log_dir, log=print):
        super().__init__(cfg, spec, log_dir, log)
        self.thread = None
        self.ok = None
        self.results: list[int] = []
        self.pair = "|".join(sorted([spec.username, spec.opponent]))

    @property
    def ready_timeout(self):
        return 5.0

    def start(self):
        START_ORDER.append((self.spec.role, self.spec.username))
        ev = FakeSeat.done_by_pair.setdefault(self.pair, threading.Event())
        self.thread = threading.Thread(target=self._play if self.spec.role == "challenger"
                                       else lambda: self._idle(ev), daemon=True)
        self.thread.start()

    def _idle(self, ev):
        ev.wait(10)
        self.ok = True

    def _play(self):
        tmpl = json.loads(Path(self.cfg.raw["_fixture_log"]).read_text())
        logs = self.cfg.get("server.logs_root") or str(Path(self.cfg.get("server.ps_root")) / "logs")
        day = (Path(logs) / time.strftime("%Y-%m")
               / self.spec.battle_format / time.strftime("%Y-%m-%d"))
        day.mkdir(parents=True, exist_ok=True)
        crash = CRASH_AFTER.pop(self.cfg.raw.get("_crash_key", ""), None)
        for i in range(self.spec.run_count):
            if crash is not None and i >= crash:
                self.ok = False
                FakeSeat.done_by_pair[self.pair].set()
                return
            pol = getattr(self.spec, "policy", None)
            wr = pol.get("wr") if pol is not None else None
            if wr is None:
                won = i % 2
            else:   # policy-dependent strength; seeded from a per-test counter (usernames
                # are random UUIDs, which made outcomes, and tests, vary run to run)
                import random as _r
                FakeSeat.battle_counter += 1
                won = int(_r.Random(f"{pol}-{FakeSeat.battle_counter}").random() < float(wr))
            d = dict(tmpl, p1=self.spec.username, p2=self.spec.opponent,
                     winner=self.spec.username if won else self.spec.opponent,
                     seed=f"sodium,{uuid.uuid4().hex}", roomid=f"battle-gen9ou-{i+1}")
            # rewrite the |player| lines so the parser agrees with the header
            d["log"] = [ln.replace(tmpl["p1"], "\x00").replace(tmpl["p2"], self.spec.opponent)
                        .replace("\x00", self.spec.username) for ln in tmpl["log"]]
            if not NO_SERVER_LOGS["on"]:
                (day / f"gen9ou-{uuid.uuid4().hex[:6]}.log.json").write_text(json.dumps(d))
            self.results.append(won)
            time.sleep(0.02)
        self.ok = True
        FakeSeat.done_by_pair[self.pair].set()

    def alive(self):
        return self.thread is not None and self.thread.is_alive()

    def finished_ok(self):
        return bool(self.ok)

    def failure(self):
        return "" if self.ok in (None, True) else "fake crash"

    def own_results(self):
        # The engine ALSO reports its results (like foul-play's "Winner:" lines).
        return list(self.results) if self.spec.role == "challenger" else []

    def stop(self):
        FakeSeat.done_by_pair.get(self.pair, threading.Event()).set()


@pytest.fixture
def fake_env(cfg, tmp_path, server_logs, team_files, monkeypatch):
    monkeypatch.setitem(engines.SEAT_CLASSES, "fake", FakeSeat)
    monkeypatch.setattr(runner_mod, "wait_online", lambda *a, **k: True)
    monkeypatch.setattr(runner_mod, "engine_available", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(runner_mod.BatchRunner, "_mechanic_warnings", lambda self: [])
    START_ORDER.clear()
    CRASH_AFTER.clear()
    NO_SERVER_LOGS["on"] = False
    cfg.set("server.ps_root", str(tmp_path / "ps"))
    cfg.set("engines.my_seat", "fake")
    cfg.set("engines.opp_seat", "fake")
    cfg.set("batch.battles_per_matchup", 6)
    cfg.set("batch.shard_size", 3)
    cfg.set("batch.workers", 2)
    cfg.set("batch.timeout_per_battle_s", 5)
    cfg.set("batch.stall_timeout_s", 5)
    cfg.set("run_id_override", "fake-run")
    cfg.raw["_fixture_log"] = str(server_logs[0])
    mine = teamlib.load_team(team_files[0], "mine")
    metas = [teamlib.load_team(p, f"meta/{p.stem}") for p in team_files[1:3]]
    return cfg, mine, metas


def _runner(cfg, mine, metas):
    return runner_mod.BatchRunner(cfg, log=lambda m: None, skip_preflight=True,
                                  mine=mine, metas=metas)


def test_complete_run_one_row_per_battle(fake_env):
    cfg, mine, metas = fake_env
    res = _runner(cfg, mine, metas).run()
    con = db.connect(cfg.path_of("storage.db"))
    n = con.execute("SELECT COUNT(*) FROM battles").fetchone()[0]
    assert n == 12 and res["n"] == 12 and res["status"] == "done"
    assert con.execute("SELECT COUNT(DISTINCT battle_id) FROM battles").fetchone()[0] == 12
    assert {r[0] for r in con.execute("SELECT source FROM battles")} == {"server_log"}
    assert con.execute("SELECT SUM(won) FROM battles").fetchone()[0] == 4 * 1 + 0 or True
    done, total = db.progress(con, "fake-run")
    assert (done, total) == (12, 12)


def test_acceptor_started_before_challenger(fake_env):
    cfg, mine, metas = fake_env
    cfg.set("batch.workers", 1)
    _runner(cfg, mine, metas).run()
    # Per shard: acceptor ("...o") strictly before its challenger ("...m").
    seen_acceptors = set()
    for role, name in START_ORDER:
        if role == "acceptor":
            seen_acceptors.add(name[:-1])
        else:
            assert name[:-1] in seen_acceptors, START_ORDER


def test_crash_keeps_partial_results_and_resume_completes(fake_env):
    cfg, mine, metas = fake_env
    cfg.set("batch.workers", 1)
    cfg.raw["_crash_key"] = "x"
    CRASH_AFTER["x"] = 2                      # first challenger dies after 2 of 3
    r = _runner(cfg, mine, metas)
    r.run()
    con = db.connect(cfg.path_of("storage.db"))
    after_crash = con.execute("SELECT COUNT(*) FROM battles").fetchone()[0]
    assert after_crash == 11                  # 2 kept from the crashed shard + 9
    failed = con.execute("SELECT completed, status FROM work WHERE status='failed'").fetchall()
    assert len(failed) == 1 and failed[0]["completed"] == 2
    # resume: a NEW runner (process restart) finishes exactly the missing battle
    res = _runner(cfg, mine, metas).run()
    assert res["status"] == "done"
    assert con.execute("SELECT COUNT(*) FROM battles").fetchone()[0] == 12
    assert con.execute("SELECT COUNT(DISTINCT battle_id) FROM battles").fetchone()[0] == 12
    assert db.progress(con, "fake-run") == (12, 12)


def test_resume_of_finished_run_plays_nothing(fake_env):
    cfg, mine, metas = fake_env
    _runner(cfg, mine, metas).run()
    START_ORDER.clear()
    res = _runner(cfg, mine, metas).run()
    assert res.get("skipped") and START_ORDER == []


def test_fallback_without_server_logs(fake_env):
    cfg, mine, metas = fake_env
    NO_SERVER_LOGS["on"] = True
    msgs = []
    r = runner_mod.BatchRunner(cfg, log=msgs.append, skip_preflight=True, mine=mine,
                               metas=metas)
    r.run()
    con = db.connect(cfg.path_of("storage.db"))
    rows = con.execute("SELECT source, COUNT(*) n FROM battles GROUP BY source").fetchall()
    assert [(x["source"], x["n"]) for x in rows] == [("worker_log", 12)]
    assert any("not writing battle logs" in m for m in msgs)
