#!/usr/bin/env python3
"""Phase 2 acceptance: SIGKILL a training session mid-run, resume it, and prove
that no battle was lost or counted twice.

    python scripts/killtest.py [--config cfg.yaml] [--kill-after 40] [--battles 160]

"Lost" = a battle the server logged for one of this session's seat pairs that
is not in the battles table. "Duplicated" = the same battle (seed) recorded
twice. Both must be zero.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pokelab import config as cfgmod  # noqa: E402
from pokelab.battlelog import ServerLogWatcher  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=None)
    ap.add_argument("--kill-after", type=float, default=40)
    ap.add_argument("--battles", type=int, default=160)
    a = ap.parse_args()
    cfg = cfgmod.load(a.config)
    py = sys.executable
    base = [py, str(ROOT / "pokelab.py")]
    cargs = ["--config", a.config] if a.config else []
    t0 = time.time()
    p = subprocess.Popen(base + ["train", *cargs, "--battles", str(a.battles)],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         start_new_session=True)
    sid = None
    import threading

    def reader():
        nonlocal sid
        for line in p.stdout:
            if sid is None and "session " in line and " created" in line:
                sid = line.split("session ", 1)[1].split()[0]
    threading.Thread(target=reader, daemon=True).start()
    while time.time() - t0 < a.kill_after or sid is None:
        time.sleep(0.5)
    print(f"SIGKILL after {time.time() - t0:.0f}s (session {sid})")
    os.killpg(p.pid, signal.SIGKILL)       # the whole process group, seats included
    p.wait()
    con = sqlite3.connect(cfg.path_of("storage.db"))
    con.row_factory = sqlite3.Row
    running = con.execute("SELECT COUNT(*) FROM session_jobs WHERE session_id=? AND "
                          "status='running'", (sid,)).fetchone()[0]
    before = con.execute("SELECT COUNT(*) FROM battles WHERE run_id=?", (sid,)).fetchone()[0]
    print(f"after kill: {before} battles recorded, {running} job(s) left 'running'")

    r = subprocess.run(base + ["resume", sid, *cargs, "--battles", str(a.battles)],
                       capture_output=True, text=True)
    tail = [ln for ln in (r.stdout + r.stderr).splitlines()
            if "[resume]" in ln or "status=" in ln or "Error" in ln or "Traceback" in ln]
    print(f"resume exit code {r.returncode}")
    print("\n".join(tail[-15:]))

    # ---- audit ----------------------------------------------------------
    rows = con.execute("SELECT battle_id, seed, job_id FROM battles WHERE run_id=?",
                       (sid,)).fetchall()
    seeds = [x["seed"] for x in rows]
    dup = len(seeds) - len(set(seeds))
    pairs = con.execute("SELECT username, peer, created_at FROM seat_map WHERE run_id=? "
                        "AND is_me=1", (sid,)).fetchall()
    w = ServerLogWatcher.for_cfg(cfg, since=t0 - 60)
    w.scan()
    logged = {b.battle_id for pr in pairs for b in w.battles_between(pr["username"], pr["peer"])}
    recorded = {x["battle_id"] for x in rows}
    lost = logged - recorded
    orphan_rows = recorded - logged
    jobs = con.execute("SELECT status, COUNT(*) n FROM session_jobs WHERE session_id=? "
                       "GROUP BY status", (sid,)).fetchall()
    over = con.execute(
        "SELECT COUNT(*) FROM session_jobs j WHERE session_id=? AND "
        "(SELECT COUNT(*) FROM battles b WHERE b.job_id=j.job_id) > j.target", (sid,)
    ).fetchone()[0]
    out = {"session": sid, "recorded": len(recorded), "server_logged": len(logged),
           "lost": len(lost), "duplicated": dup, "recorded_without_log": len(orphan_rows),
           "jobs_over_target": over, "jobs": {j["status"]: j["n"] for j in jobs}}
    print(json.dumps(out, indent=1))
    ok = not lost and not dup and not orphan_rows
    print("PASS: nothing lost, nothing duplicated" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
