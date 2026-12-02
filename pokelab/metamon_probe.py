"""`pokelab probe-metamon`: what does the installed Metamon actually offer?

The installer runs this after installing Metamon (v13's installer called a
`--probe-metamon` flag that did not exist, so pokelab.py fell through and
opened the GUI in the middle of the install).

Nothing about Metamon's CLI is hardcoded: the probe imports the package inside
its own venv and reads the argparse definition of `metamon.rl.evaluate`.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .engines import SHIMS, venv_python

# Flags the MetamonSeat adapter relies on. If a future Metamon renames one,
# the probe says so instead of the run failing mysteriously.
REQUIRED_FLAGS = ["--agent", "--eval_type", "--username", "--opponent_username",
                  "--role", "--gens", "--formats", "--total_battles", "--team_set",
                  "--temperature"]


def run_probe(cfg) -> dict:
    py_cfg = cfg.get("engines.metamon.python") or ""
    if not py_cfg:
        return {"ok": False, "error": "engines.metamon.python is not set"}
    py = venv_python(py_cfg)
    if not Path(py).exists():
        return {"ok": False, "error": f"interpreter missing: {py}"}
    env = {"METAMON_CACHE_DIR": str(cfg.path_of("engines.metamon.cache_dir"))}
    import os
    try:
        r = subprocess.run([py, str(SHIMS / "metamon_launch.py"), "--probe"],
                           capture_output=True, text=True, timeout=300,
                           cwd=str(cfg.path_of("engines.metamon.root")),
                           env=dict(os.environ, **env))
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("{")), "")
    if not line:
        return {"ok": False, "error": (r.stderr or r.stdout).strip()[-600:]}
    d = json.loads(line)
    flags = set(d.get("evaluate_flags") or [])
    d["missing_flags"] = [f for f in REQUIRED_FLAGS if f not in flags]
    d["challenge_mode"] = "challenge" in (d.get("eval_types") or [])
    py_ok = tuple(int(x) for x in d.get("python", "0.0").split(".")[:2]) < (3, 12)
    d["python_ok"] = py_ok
    agent = cfg.get("engines.metamon.agent") or "Kakuna"
    d["agent"] = agent
    d["agent_known"] = agent in (d.get("models") or [])
    d["ok"] = (not d.get("metamon_error") and not d.get("amago_error")
               and not d["missing_flags"] and d["challenge_mode"] and py_ok
               and d["agent_known"])
    return d


def probe_metamon(cfg, as_json: bool = False) -> int:
    d = run_probe(cfg)
    if as_json:
        print(json.dumps(d))
        return 0 if d.get("ok") else 1
    print("\n=== Metamon probe ===")
    if d.get("error"):
        print(f"  [FAIL] {d['error']}")
        return 1
    def line(ok, label, detail=""):
        print(f"  [{'ok  ' if ok else 'FAIL'}] {label:<26} {detail}")
    line(not d.get("metamon_error"), "metamon importable", d.get("metamon_dist") or d.get("metamon_error", ""))
    line(not d.get("amago_error"), "amago importable", d.get("amago_error", ""))
    line(d["python_ok"], "python < 3.12", d.get("python", ""))
    line(d["challenge_mode"], "evaluate --eval_type challenge", d.get("evaluate_module", ""))
    line(not d["missing_flags"], "required CLI flags", ", ".join(d["missing_flags"]) or "all present")
    line(d["agent_known"], f"agent {d['agent']}", f"{len(d.get('models') or [])} models known")
    accel = "CUDA" if d.get("cuda") else ("ROCm" if d.get("rocm") else "CPU only")
    print(f"  [info] torch {d.get('torch', '?')} - {accel}; flash-attn "
          f"{'present' if d.get('flash_attn') else 'missing -> PokeLab attention shim will be used'}")
    print(f"  [info] METAMON_CACHE_DIR = {d.get('cache_dir')}")
    print("  OK" if d["ok"] else "  NOT READY")
    return 0 if d["ok"] else 1
