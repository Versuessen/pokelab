"""Phase 6: the desktop app's local API and the component installer."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from pokelab import api as A
from pokelab import components as C
from pokelab import showdown

TOKEN = "t0k3n"


# ------------------------------------------------------------- task whitelist
def test_unknown_task_kind_is_rejected():
    with pytest.raises(ValueError):
        A.build_argv("shell", {"cmd": "rm -rf /"})


def test_component_task_only_installs_known_components():
    argv, _ = A.build_argv("component", {"name": "showdown"})
    assert argv == ["components", "install", "showdown"]
    with pytest.raises(ValueError):
        A.build_argv("component", {"name": "../../evil"})


def test_train_mode_is_whitelisted():
    with pytest.raises(ValueError):
        A.build_argv("train", {"mode": "ladder"})
    argv, _ = A.build_argv("train", {"mode": "build", "budget": "30m"})
    assert argv[:3] == ["train", "--mode", "build"] and "--budget" in argv


@pytest.mark.parametrize("bad", ["../../etc/passwd", "/etc/passwd"])
def test_paths_must_stay_inside_the_lab(bad):
    with pytest.raises(ValueError):
        A.build_argv("plan", {"team": bad})
    with pytest.raises(ValueError):
        A._safe_rel("../secrets.txt", "teams")


def test_review_accepts_public_replays_and_lab_files_only():
    argv, _ = A.build_argv("review", {"source": "https://replay.pokemonshowdown.com/gen9ou-1"})
    assert argv[1].startswith("https://replay.pokemonshowdown.com/")
    with pytest.raises(ValueError):
        A.build_argv("review", {"source": "https://play.pokemonshowdown.com/battle-gen9ou-1"})


def test_no_task_kind_reaches_a_live_battle():
    """Every whitelisted kind maps to a local pokelab.py command; none of them is a
    ladder, login or play command (non-negotiable: no live in-battle assistance)."""
    kinds = {"train": {"mode": "optimize"}, "resume": {"session": "s"}, "confirm": {"session": "s"},
             "humanize": {}, "ablate": {}, "plan": {}, "collect": {}, "component": {"name": "node"},
             "build-field": {}, "calibrate": {}}
    for kind, p in kinds.items():
        argv, _ = A.build_argv(kind, p)
        assert not {"ladder", "login", "challenge", "accept"} & set(argv), kind


# ------------------------------------------------------------------ HTTP layer
@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), A.make_handler(A.API(TOKEN)))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def call(base, method, path, body=None, token=TOKEN, origin=None):
    req = urllib.request.Request(base + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if origin:
        req.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_api_requires_the_launch_token(server):
    assert call(server, "GET", "/api/health", token=None)[0] == 401
    assert call(server, "GET", "/api/health", token="wrong")[0] == 401
    code, _, body = call(server, "GET", "/api/health")
    assert code == 200 and json.loads(body)["ok"] is True


def test_status_lists_every_component(server):
    code, _, body = call(server, "GET", "/api/status")
    assert code == 200
    names = [c["name"] for c in json.loads(body)["components"]]
    assert names == C.ORDER


def test_unknown_task_over_http_is_a_400(server):
    code, _, body = call(server, "POST", "/api/tasks", {"kind": "shell", "params": {}})
    assert code == 400 and "unknown task kind" in json.loads(body)["error"]


def test_team_writes_are_confined_to_teams(server):
    code, _, _ = call(server, "PUT", "/api/team", {"path": "../pokelab/evil.txt", "text": "x"})
    assert code == 400
    code, _, _ = call(server, "PUT", "/api/team", {"path": "teams/x.py", "text": "x"})
    assert code == 400


def test_file_route_does_not_escape_its_folder(server):
    code, _, _ = call(server, "GET", "/files/docs/..%2F..%2Fpokelab%2Fapi.py")
    assert code == 404


def test_cors_only_for_the_app_origins(server):
    _, h, _ = call(server, "GET", "/api/health", origin="https://evil.example")
    assert "Access-Control-Allow-Origin" not in h
    _, h, _ = call(server, "GET", "/api/health", origin="tauri://localhost")
    assert h.get("Access-Control-Allow-Origin") == "tauri://localhost"


def test_reading_the_numbers_doc_renders(server):
    code, h, body = call(server, "GET", "/api/doc/how-to-read-the-numbers")
    assert code == 200 and h["Content-Type"].startswith("text/html")
    assert b"interval" in body.lower()


# ------------------------------------------------------------------ components
def _touch(p: Path) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("")
    return p


def test_npm_runs_through_node_linux_layout(tmp_path):
    node = _touch(tmp_path / "node" / "bin" / "node")
    cli = _touch(tmp_path / "node" / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js")
    assert C.npm_command(str(node)) == [str(node), str(cli.resolve())]


def test_npm_runs_through_node_windows_layout(tmp_path):
    node = _touch(tmp_path / "node" / "node.exe")
    cli = _touch(tmp_path / "node" / "node_modules" / "npm" / "bin" / "npm-cli.js")
    assert C.npm_command(str(node)) == [str(node), str(cli.resolve())]


def test_tarball_install_keeps_its_commit(tmp_path):
    (tmp_path / ".pokelab-commit").write_text(C.SHOWDOWN_COMMIT + "\n")
    assert showdown.commit(tmp_path) == C.SHOWDOWN_COMMIT[:12]


def test_unknown_component_install_fails_cleanly(cfg):
    with pytest.raises((ValueError, C.ComponentError, KeyError)):
        C.install(cfg, "not-a-component", log=lambda *_: None)


def test_task_log_drops_terminal_colours():
    assert A.ANSI.sub("", "\x1b[0;32m[ok]\x1b[0m   rust 1.97") == "[ok]   rust 1.97"


def test_old_running_sessions_are_marked_stale():
    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    new = datetime.now(timezone.utc).isoformat()
    assert A._mark_stale({"status": "running", "updated_at": old})["status"] == "stale"
    assert A._mark_stale({"status": "running", "updated_at": new})["status"] == "running"
    assert A._mark_stale({"status": "done", "updated_at": old})["status"] == "done"
