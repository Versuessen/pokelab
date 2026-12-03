"""SQLite access. Autocommit + WAL so concurrent workers/UI never block.

Schema changes are additive and applied in `migrate()`, so a v13 database
opens fine and keeps its history.
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Columns added to v13 tables. (table, column, type)
ADDED_COLUMNS = [
    ("battles", "room_id", "TEXT"),
    ("battles", "format", "TEXT"),
    ("battles", "p1", "TEXT"),
    ("battles", "p2", "TEXT"),
    ("battles", "my_side", "TEXT"),
    ("battles", "end_type", "TEXT"),
    ("battles", "source", "TEXT"),          # server_log | worker_log | legacy
    ("battles", "my_engine", "TEXT"),
    ("battles", "opp_engine", "TEXT"),
    ("battles", "my_team_id", "TEXT"),
    ("battles", "opp_team_id", "TEXT"),
    ("battles", "shard", "INTEGER"),
    ("runs", "kind", "TEXT DEFAULT 'batch'"),   # batch | calibration | probe | optimize
    ("runs", "ps_commit", "TEXT"),
    ("runs", "engine_versions", "TEXT"),
    ("runs", "opp_engine_detail", "TEXT"),
    ("seat_map", "engine", "TEXT"),
    ("matchups", "weight", "REAL"),
    ("matchups", "archetype", "TEXT"),
    ("matchups", "source", "TEXT"),
    ("runs", "field_id", "TEXT"),
    ("battles", "job_id", "TEXT"),
    ("seat_map", "job_id", "TEXT"),
    ("seat_map", "peer", "TEXT"),
    ("session_jobs", "my_engine", "TEXT"),
    ("session_jobs", "opp_engine", "TEXT"),
]

_lock = threading.Lock()


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=60, isolation_level=None,
                          check_same_thread=False)
    con.row_factory = sqlite3.Row
    with _lock:
        con.executescript((HERE / "schema.sql").read_text())
        migrate(con)
    return con


def migrate(con: sqlite3.Connection) -> None:
    for table, col, typ in ADDED_COLUMNS:
        have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
        if col not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    # Indexes on added columns must come after the columns exist.
    con.execute("CREATE INDEX IF NOT EXISTS ix_battles_room ON battles(room_id)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_battles_job ON battles(job_id)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_seatmap_job ON seat_map(job_id)")


def run_summary(con: sqlite3.Connection, run_id: str) -> dict:
    row = con.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(won),0) wins, AVG(turns) turns "
        "FROM battles WHERE run_id=? AND won IS NOT NULL", (run_id,)
    ).fetchone()
    n = row["n"] or 0
    return {"n": n, "wins": row["wins"] or 0,
            "wr": (row["wins"] / n) if n else 0.0,
            "avg_turns": row["turns"] or 0.0}


def leaderboard(con: sqlite3.Connection, limit: int = 100) -> list[dict]:
    rows = con.execute(
        "SELECT r.run_id, r.run_name, r.my_team_name, r.my_team_id, r.battle_format,"
        "       r.my_engine, r.opp_engine, r.git_sha, r.started_at, r.status,"
        "       COUNT(b.battle_id) n, COALESCE(SUM(b.won),0) wins,"
        "       ROUND(AVG(b.won)*100,2) wr "
        "FROM runs r LEFT JOIN battles b "
        "  ON b.run_id=r.run_id AND b.won IS NOT NULL "
        "WHERE COALESCE(r.kind,'batch') IN ('batch','optimize') "
        "GROUP BY r.run_id HAVING n > 0 ORDER BY wr DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


def progress(con: sqlite3.Connection, run_id: str) -> tuple[int, int]:
    row = con.execute(
        "SELECT COALESCE(SUM(completed),0) done, COALESCE(SUM(target),0) total "
        "FROM work WHERE run_id=?", (run_id,)).fetchone()
    return int(row["done"]), int(row["total"])


def unfinished_runs(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        "SELECT r.run_id, r.run_name, r.battle_format,"
        "  (SELECT COALESCE(SUM(completed),0) FROM work w WHERE w.run_id=r.run_id) done,"
        "  (SELECT COALESCE(SUM(target),0)    FROM work w WHERE w.run_id=r.run_id) total "
        "FROM runs r WHERE r.status != 'done' AND COALESCE(r.kind,'batch')='batch'").fetchall()
    return [dict(r) for r in rows if r["total"] and r["done"] < r["total"]]
