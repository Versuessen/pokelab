"""SQLite access. Autocommit + WAL so concurrent workers/UI never block."""
from __future__ import annotations

import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=60, isolation_level=None,
                          check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript((HERE / "schema.sql").read_text())
    return con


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
        "       COUNT(b.battle_id) n, ROUND(AVG(b.won)*100,2) wr "
        "FROM runs r LEFT JOIN battles b "
        "  ON b.run_id=r.run_id AND b.won IS NOT NULL "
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
        "FROM runs r WHERE r.status != 'done'").fetchall()
    return [dict(r) for r in rows if r["total"] and r["done"] < r["total"]]
