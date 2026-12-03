#!/usr/bin/env python3
"""PokeLab launcher. This is the only file you need to run.

    python pokelab.py            # launch the control hub UI
    python pokelab.py --cli run  # headless: run a batch from config
    python pokelab.py --doctor   # environment check only
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

MIN_PY = (3, 10)


def _die(msg: str) -> None:
    print(f"\n  !! {msg}\n", file=sys.stderr)
    # Keep the window open if double-clicked on Windows.
    if os.name == "nt" and sys.stdin.isatty():
        input("Press Enter to close...")
    sys.exit(1)


def main() -> None:
    if sys.version_info < MIN_PY:
        _die(f"Python {MIN_PY[0]}.{MIN_PY[1]}+ required, found {sys.version.split()[0]}")

    args = sys.argv[1:]

    # `plan --vs` is an offline lookup that must answer fast (< 2 s): skip the
    # full CLI import tree and never touch a server.
    if args[:1] == ["plan"] and "--vs" in args:
        from pokelab.strategy.vs import main as vs_main
        sys.exit(vs_main(args[1:]))

    if "--doctor" in args:
        from pokelab.doctor import run_doctor
        sys.exit(0 if run_doctor(verbose=True) else 1)

    if "--probe-logs" in args:
        from pokelab import config as cfgmod
        from pokelab.probe import probe_logs
        sys.exit(probe_logs(cfgmod.load()))

    if "--repair" in args:
        from pokelab import config as cfgmod
        from pokelab.preflight import check_run, report
        cfg = cfgmod.load()
        print("running repairs and preflight...")
        sys.exit(0 if report(check_run(cfg, log=print, repair=True)) else 1)

    if "--probe-network" in args:
        from pokelab import config as cfgmod
        from pokelab.probe import probe_network
        sys.exit(probe_network(cfgmod.load()))

    if "--probe-metamon" in args:
        # Called by the installers. (v13 had no handler for this flag, so the
        # installer's verify step fell through and launched the GUI.)
        from pokelab import config as cfgmod
        from pokelab.metamon_probe import probe_metamon
        sys.exit(probe_metamon(cfgmod.load()))

    if "--cli" in args:
        from pokelab.cli import main as cli_main
        sys.exit(cli_main(args[args.index("--cli") + 1:]))

    # New style: `python pokelab.py calibrate --engine scripted`
    if args and not args[0].startswith("-"):
        from pokelab.cli import COMMANDS, main as cli_main
        if args[0] in COMMANDS:
            sys.exit(cli_main(args))
        _die(f"unknown command {args[0]!r}. Commands: {', '.join(COMMANDS)}")

    if "--web" in args:
        from pokelab.web import serve
        port = 8770
        if "--port" in args:
            port = int(args[args.index("--port") + 1])
        serve(port)
        return

    try:
        import tkinter  # noqa: F401
    except ImportError:
        _die(
            "tkinter is missing.\n"
            "  Ubuntu/WSL:  sudo apt install python3-tk\n"
            "  macOS brew:  brew install python-tk\n"
            "Or use the browser interface:  python pokelab.py --web"
        )

    from pokelab.ui.app import launch
    try:
        launch(ROOT)
        return
    except Exception as exc:
        print(f"\n  The desktop window could not start: {exc}")
        print("  Falling back to the browser interface.\n")
        from pokelab.web import serve
        serve(8770)
        return


if __name__ == "__main__":
    main()
