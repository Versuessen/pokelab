"""Shared fixtures. Tests never touch the real data/ directory or current.yaml."""
from __future__ import annotations

import copy
import shutil
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT))

from pokelab.config import DEFAULTS, Config  # noqa: E402


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


PS_ROOT = ROOT / "external" / "pokemon-showdown"
HAVE_SHOWDOWN = (PS_ROOT / "dist" / "sim" / "index.js").exists() and bool(shutil.which("node"))
SERVER_UP = _port_open("localhost", 8000)

needs_showdown = pytest.mark.skipif(not HAVE_SHOWDOWN, reason="Showdown checkout + node not available")
needs_server = pytest.mark.skipif(not (HAVE_SHOWDOWN and SERVER_UP),
                                  reason="no local Showdown server on localhost:8000")


@pytest.fixture
def cfg(tmp_path) -> Config:
    """A scratch config whose storage lives in tmp_path."""
    raw = copy.deepcopy(DEFAULTS)
    raw["storage"] = {"db": str(tmp_path / "lab.sqlite"), "replays": str(tmp_path / "replays"),
                      "battlelogs": str(tmp_path / "battlelogs"), "reports": str(tmp_path / "rep")}
    raw["server"]["ps_root"] = str(PS_ROOT)
    return Config(raw, None)


@pytest.fixture
def server_logs() -> list[Path]:
    return sorted((FIX / "serverlogs").glob("*.log.json"))


@pytest.fixture
def team_files() -> list[Path]:
    return sorted((FIX / "teams").glob("*.txt"))
