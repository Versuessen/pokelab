"""v2.5: pause/resume control files, queue, helper PC auth, names with battle evidence."""
from __future__ import annotations

import json
import threading
import time
import zipfile

import pytest

from pokelab import api as apimod
from pokelab import appdata, control, helper, teamname


# ---------------------------------------------------------------- control files
def test_control_files_call_handlers(tmp_path, monkeypatch):
    prefix = tmp_path / "task"
    monkeypatch.setenv("POKELAB_CONTROL", str(prefix))
    monkeypatch.delenv("POKELAB_PARENT_PID", raising=False)
    monkeypatch.setattr(control, "_started", False)
    got = []
    control.set_handlers(pause=lambda: got.append("pause"), resume=lambda: got.append("resume"),
                         quit=lambda: got.append("quit"))
    control.watch()
    for kind in ("pause", "resume", "quit"):
        (tmp_path / f"task.{kind}").write_text("1")
        t0 = time.time()
        while kind not in got and time.time() - t0 < 3:
            time.sleep(0.05)
        assert kind in got
        assert not (tmp_path / f"task.{kind}").exists()      # consumed
    control.set_handlers()


# ---------------------------------------------------------------- queue
def test_training_waits_in_queue(monkeypatch):
    monkeypatch.setattr(apimod, "CURRENT", None)
    a = apimod.API("t")
    spawned = []
    monkeypatch.setattr(apimod.Task, "spawn", lambda self: spawned.append(self.id) or setattr(self, "status", "running"))

    class Busy:
        kind, status = "auto", "running"
        def alive(self): return True
    a.tasks["busy"] = Busy()
    t = a.start_task("resume", {"session": "x"})
    assert t["status"] == "queued" and t["queue"] == 1
    assert a.busy_training()
    a.tasks["busy"].status = "paused"                     # a paused training uses no CPU
    assert not a.busy_training()
    q = a.queue()
    assert q and q[0].status == "queued"
    q[0].stop()                                           # removing it from the queue
    assert q[0].status == "stopped" and not a.queue()


def test_app_settings_clamp(tmp_path, monkeypatch):
    monkeypatch.setattr(apimod, "APP_SETTINGS", tmp_path / "s.json")
    d = apimod.save_app_settings({"reserve_cores": 999, "notify": False})
    assert d["reserve_cores"] == d["cores"] - 1 and d["notify"] is False
    assert int(apimod._task_env()["POKELAB_CORES"]) == 1


# ---------------------------------------------------------------- helper PC
def test_helper_auth_rules():
    hs = helper.HelperServer(helper.new_code(), 1, log=lambda m: None)
    body = b'{"x":1}'

    def headers(code, ts=None, nonce="n" * 16):
        ts = ts or str(int(time.time()))
        return {"X-PL-Time": ts, "X-PL-Nonce": nonce,
                "X-PL-Sig": helper.sign(code, "POST", "/helper/job", ts, body, nonce)}
    ok = headers(hs.code)
    assert hs.check("192.168.1.5", "POST", "/helper/job", ok, body) is None
    assert "local network" in hs.check("8.8.8.8", "POST", "/helper/job", ok, body)
    assert hs.check("192.168.1.5", "POST", "/helper/job", ok, body)          # replay refused
    assert hs.check("192.168.1.6", "POST", "/helper/job", headers("WRON-GCOD"), body)
    old = headers(hs.code, ts=str(int(time.time()) - 600), nonce="m" * 16)
    assert hs.check("192.168.1.5", "POST", "/helper/job", old, body)         # too old
    for i in range(10):
        hs.check("10.0.0.9", "POST", "/helper/job", headers("WRON-GCOD", nonce=f"{i:016d}"), body)
    assert "10 minutes" in hs.check("10.0.0.9", "POST", "/helper/job", headers(hs.code, nonce="z" * 16), body)


def test_helper_codes_and_addresses():
    c = helper.new_code()
    assert len(c) == 9 and c[4] == "-" and not set(c.replace("-", "")) - set(helper.ALPHABET)
    assert helper.private_address("192.168.0.10") and helper.private_address("10.1.2.3")
    assert not helper.private_address("1.1.1.1")
    # the same code typed differently is the same key
    assert helper._key("abcd-efgh") == helper._key("ABCDEFGH")


# ---------------------------------------------------------------- names
TWO_MEGAS = """Kangaskhan @ Kangaskhanite
Ability: Scrappy
- Fake Out
- Double-Edge
- Sucker Punch
- Protect

Metagross @ Metagrossite
Ability: Clear Body
- Iron Head
- Zen Headbutt
- Ice Punch
- Protect

Incineroar @ Sitrus Berry
Ability: Intimidate
- Fake Out
- Parting Shot
- Flare Blitz
- Knock Off"""


def test_mega_that_evolved_names_the_team():
    fmt = "gen9championsvgc2026regmd"
    sets = appdata.import_text(TWO_MEGAS)
    ev_k = {"Kangaskhan": {"brought": 1, "impact": 1.0, "mega": 40},
            "Metagross": {"brought": 1, "impact": 1.0, "mega": 2},
            "Incineroar": {"brought": 1, "impact": 1.0, "mega": 0}}
    ev_m = {**ev_k, "Kangaskhan": {**ev_k["Kangaskhan"], "mega": 1}, "Metagross": {**ev_k["Metagross"], "mega": 50}}
    a = teamname.team_name(fmt, sets, use_meta=False, evidence=ev_k)
    b = teamname.team_name(fmt, sets, use_meta=False, evidence=ev_m)
    assert a["name"].startswith("Mega Kangaskhan") and b["name"].startswith("Mega Metagross")
    assert a["archetype"]


def test_trick_room_archetype():
    sets = appdata.import_text("""Hatterene @ Focus Sash
Ability: Magic Bounce
Quiet Nature
IVs: 0 Spe
- Trick Room
- Expanding Force
- Dazzling Gleam
- Protect

Ursaluna @ Flame Orb
Ability: Guts
Brave Nature
IVs: 0 Spe
- Facade
- Headlong Rush
- Earthquake
- Protect

Torkoal @ Charcoal
Ability: White Smoke
Quiet Nature
IVs: 0 Spe
- Eruption
- Heat Wave
- Earth Power
- Protect""")
    r = teamname.team_name("gen9doublesou", sets, use_meta=False)
    assert r["archetype"] == "Trick Room"
    assert any("Trick Room Sweeper" in x["role"] for x in r["ranking"])


# ---------------------------------------------------------------- support file
def test_support_file_has_no_teams(tmp_path, monkeypatch):
    from pokelab import appapi
    monkeypatch.setattr(appapi, "EXPORTS", tmp_path)
    monkeypatch.setattr(apimod, "CURRENT", None)
    r = appapi.support_file({"backend": {"log": ["x"]}})
    names = zipfile.ZipFile(r["path"]).namelist()
    assert "diagnostics.txt" in names and "app.json" in names
    assert not any(n.startswith("teams/") or n.endswith(".txt") and "team" in n.lower() and n != "trainings.txt"
                   for n in names)
