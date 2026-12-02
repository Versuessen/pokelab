"""Protocol parser and the one-row-per-battle recorder."""
from pokelab import battlelog, db, telemetry


def test_parse_matches_server_summary(server_logs):
    for f in server_logs:
        b = battlelog.read(f)
        st = telemetry.parse(list(b.log))
        assert st.winner == b.winner
        assert st.turns == b.turns
        assert st.p1 == b.p1 and st.p2 == b.p2
        assert set(st.leads) == {"p1", "p2"}
        # the loser has no Pokemon left
        loser = "p2" if b.winner == b.p1 else "p1"
        fainted = sum(m.fainted for m in st.mons[loser].values())
        assert fainted == 6


def test_tera_detected(server_logs):
    teras = [sum(m.tera for side in ("p1", "p2")
                 for m in telemetry.parse(list(battlelog.read(f).log)).mons[side].values())
             for f in server_logs]
    assert any(teras), "fixture set should include a battle with Terastallization"


def test_record_is_idempotent(cfg, server_logs):
    con = db.connect(cfg.path_of("storage.db"))
    b = battlelog.read(server_logs[0])
    kw = dict(run_id="r1", matchup_id="m1", my_username=b.p1, my_engine="scripted",
              opp_engine="scripted")
    assert telemetry.record_server_battle(con, b, **kw) is True
    assert telemetry.record_server_battle(con, b, **kw) is False      # no double count
    rows = con.execute("SELECT * FROM battles").fetchall()
    assert len(rows) == 1
    r = rows[0]
    assert r["source"] == "server_log" and r["my_side"] == "p1"
    assert r["won"] == b.won_by(b.p1)
    mons = con.execute("SELECT side, slot FROM mon_battle").fetchall()
    assert len(mons) == 12
    for side in ("me", "opp"):
        assert sorted(m["slot"] for m in mons if m["side"] == side) == [1, 2, 3, 4, 5, 6]


def test_record_from_p2_perspective(cfg, server_logs):
    con = db.connect(cfg.path_of("storage.db"))
    b = battlelog.read(server_logs[0])
    telemetry.record_server_battle(con, b, run_id="r", matchup_id="m", my_username=b.p2)
    r = con.execute("SELECT won, my_side FROM battles").fetchone()
    assert r["my_side"] == "p2" and r["won"] == b.won_by(b.p2)


def test_record_rejects_foreign_battle(cfg, server_logs):
    con = db.connect(cfg.path_of("storage.db"))
    b = battlelog.read(server_logs[0])
    assert telemetry.record_server_battle(con, b, run_id="r", matchup_id="m",
                                          my_username="nobody") is False
