"""Server battle logs: parsing, unique ids, incremental watching."""
import json
import os
import shutil
import time

from pokelab import battlelog


def test_read_fixture(server_logs):
    b = battlelog.read(server_logs[0])
    assert b and b.room_id.startswith("battle-gen9ou-") and b.format == "gen9ou"
    assert b.winner in (b.p1, b.p2)
    assert b.side_of(b.p1) == "p1" and b.side_of(b.p2) == "p2"
    assert b.won_by(b.winner) == 1
    loser = b.p2 if b.winner == b.p1 else b.p1
    assert b.won_by(loser) == 0
    assert len(b.p1_team) == 6 and b.seed


def test_battle_id_unique_across_server_restarts(server_logs, tmp_path):
    # Room ids restart at 1 when Showdown restarts; ids must not collide.
    d = json.loads(server_logs[0].read_text())
    d2 = dict(d, seed="sodium,ffffffffffffffffffffffffffffffff")
    p = tmp_path / "x.log.json"
    p.write_text(json.dumps(d2))
    a, b = battlelog.read(server_logs[0]), battlelog.read(p)
    assert a.room_id == b.room_id and a.battle_id != b.battle_id


def test_partial_file_is_retried(tmp_path):
    p = tmp_path / "half.log.json"
    p.write_text('{"p1": "a", "p2"')
    assert battlelog.read(p) is None


def _install(src, ps_root, name):
    day = ps_root / "logs" / "2026-12" / "gen9ou" / "2026-12-02"
    day.mkdir(parents=True, exist_ok=True)
    dst = day / name
    shutil.copy(src, dst)
    os.utime(dst, None)
    os.utime(day, None)
    return dst


def test_watcher_incremental(server_logs, tmp_path):
    w = battlelog.ServerLogWatcher(tmp_path, "gen9ou", since=time.time())
    assert w.scan() == 0 and not w.any_logs_seen()
    _install(server_logs[0], tmp_path, "gen9ou-1.log.json")
    assert w.scan() == 1
    assert w.scan() == 0                       # never parsed twice
    b = battlelog.read(server_logs[0])
    assert len(w.battles_between(b.p1, b.p2)) == 1
    assert len(w.battles_between(b.p2.upper(), b.p1)) == 1   # toID-insensitive
    assert w.battles_between(b.p1, "somebodyelse") == []


def test_watcher_ignores_old_files(server_logs, tmp_path):
    dst = _install(server_logs[0], tmp_path, "gen9ou-1.log.json")
    old = time.time() - 3600
    os.utime(dst, (old, old))
    w = battlelog.ServerLogWatcher(tmp_path, "gen9ou", since=time.time())
    assert w.scan() == 0
