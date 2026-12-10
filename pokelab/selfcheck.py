"""Self-check: is everything PokéLab needs in place and working?

`python pokelab.py selfcheck` prints one line per check:

    [check] ok|Battle simulator|Pokémon Showdown fa76963 installed
    [check] fail|Training database|integrity check failed: ...

and ends with a real battle between two bots on the local simulator (the same
path a training uses). The app shows these lines as a checklist. Read-only:
it changes nothing except playing that one battle.
"""
from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def line(ok: bool | None, name: str, detail: str) -> None:
    state = "ok" if ok else ("warn" if ok is None else "fail")
    print(f"[check] {state}|{name}|{detail}".replace("\n", " "), flush=True)


def _db(path: Path, name: str) -> None:
    if not path.exists():
        line(None, name, "not created yet (made on first use)")
        return
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        r = con.execute("PRAGMA quick_check").fetchone()[0]
        size = path.stat().st_size / 1e6
        con.close()
        line(r == "ok", name, f"intact ({size:.0f} MB)" if r == "ok" else f"integrity check failed: {r}")
    except sqlite3.Error as e:
        line(False, name, f"could not be opened: {e}")


def main(cfg) -> int:
    from . import doctor
    t0 = time.time()
    required_fail = False
    for c in doctor.all_checks(cfg):
        if c.name.lower().startswith(("tk", "rust")):
            continue                      # developer tools, not needed by the app
        ok = c.ok if (c.required or c.ok) else None
        line(ok, c.name, c.detail + (f" — {c.fix}" if not c.ok and c.fix else ""))
        required_fail |= (not c.ok and c.required)
    for rel in ("data", "teams", "exports"):
        p = ROOT / rel
        try:
            p.mkdir(parents=True, exist_ok=True)
            probe = p / ".write-test"
            probe.write_text("x", "utf-8")
            probe.unlink()
            line(True, f"Folder {rel}/", "writable")
        except OSError as e:
            line(False, f"Folder {rel}/", f"not writable: {e}")
            required_fail = True
    _db(cfg.path_of("storage.db"), "Training database")
    try:
        from . import library
        _db(library.DB,
            "Team library")
    except Exception as e:
        line(None, "Team library", f"not checked: {e}")
    try:
        from . import appdata
        ok = appdata.icons_ready()
        line(True if ok else None, "Pokémon icons", "present" if ok else "not downloaded yet (letters are shown instead)")
    except Exception:
        pass
    line(True, "Processor cores", f"{os.cpu_count()} (trainings use {os.environ.get('POKELAB_CORES') or 'most'})")
    # a real battle, the way trainings play them
    import asyncio
    from .cli import _server
    from .scripted import smoke_test
    b0 = time.time()
    srv = None
    try:
        srv = _server(cfg)
        ok = asyncio.run(smoke_test(cfg))
        line(bool(ok), "Test battle", ("two bots finished a battle in " + (f"{time.time() - b0:.0f} s" if time.time() - b0 >= 1 else "under a second")) if ok
             else "the bots could not finish a battle (see the details)")
        required_fail |= not ok
    except BaseException as e:            # noqa: BLE001 - report, never crash the check
        line(False, "Test battle", f"{type(e).__name__}: {e}")
        required_fail = True
    finally:
        if srv:
            srv.stop()
    print(f"[selfcheck] done in {time.time() - t0:.0f} s: {'problems found' if required_fail else 'all good'}",
          flush=True)
    return 1 if required_fail else 0
