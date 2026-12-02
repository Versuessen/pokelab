"""Empirical probes: ask the installed tools what they actually support."""
from __future__ import annotations

import os
import platform
import re
import socket
import subprocess
import sys
from pathlib import Path

def _is_wsl() -> bool:
    if platform.system() != "Linux":
        return False
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except Exception:
        return False


def probe_network(cfg) -> int:
    host = cfg.get("server.host")
    port = int(cfg.get("server.port"))
    print("\n=== Network probe ===")
    print(f"platform: {platform.system()} {platform.release()}")
    print(f"WSL:      {'yes' if _is_wsl() else 'no'}")
    print(f"target:   {host}:{port}\n")

    targets = [(host, port, "configured host")]
    if _is_wsl():
        win_ip = _windows_host_ip()
        if win_ip:
            targets.append((win_ip, port, "Windows host (via default route)"))
        targets.append(("127.0.0.1", port, "WSL loopback"))

    reachable = []
    for h, p, label in targets:
        ok = _can_connect(h, p)
        print(f"  [{'OK ' if ok else 'no '}] {h}:{p}  ({label})")
        if ok:
            reachable.append((h, label))

    if reachable:
        h, label = reachable[0]
        print(f"\nReachable via {h} ({label}).")
        if h != host:
            print(f"Set server.host to {h} in Settings, or enable mirrored networking.")
        return 0

    print("\nNothing reachable. Most likely causes, in order:\n")
    if _is_wsl():
        print("1. Server is running on WINDOWS, you are in WSL.")
        print("   In NAT mode (the default), WSL cannot reach the Windows host")
        print("   via 'localhost'. Two fixes:")
        print("   a) BEST: run the Showdown server inside WSL too. One environment,")
        print("      no boundary. `bash setup/setup-wsl.sh` does this.")
        print("   b) Enable mirrored networking. In Windows, create/edit")
        print("      %UserProfile%\\.wslconfig with:")
        print("          [wsl2]")
        print("          networkingMode=mirrored")
        print("      then run `wsl --shutdown` in PowerShell and reopen WSL.")
        print("      Requires Windows 11 22H2+ and WSL 2.0.0+ (`wsl --version`).")
        print("   c) Allow it through Windows Defender Firewall (PowerShell as admin):")
        print("      New-NetFirewallRule -DisplayName 'WSL Showdown' -Direction Inbound "
              "-LocalPort 8000 -Protocol TCP -Action Allow")
    else:
        print("1. The server isn't running. Start it from the Setup tab,")
        print("   or: cd external/pokemon-showdown && node pokemon-showdown start --no-security")
        print("2. Something else owns the port. PokeLab auto-picks a free one on start.")
    return 1


def _can_connect(host: str, port: int, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _windows_host_ip() -> str | None:
    """In WSL2 NAT mode the Windows host is the default gateway."""
    try:
        out = subprocess.run(["ip", "route", "show", "default"],
                             capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"default via (\d+\.\d+\.\d+\.\d+)", out)
        if m:
            return m.group(1)
    except Exception:
        pass
    try:
        for line in Path("/etc/resolv.conf").read_text().splitlines():
            if line.startswith("nameserver"):
                return line.split()[1]
    except Exception:
        pass
    return None


def probe_logs(cfg) -> int:
    """Where are the battle logs, and are they being written at all?"""
    from pathlib import Path
    ps_root = cfg.path_of("server.ps_root")
    logs = ps_root / "logs"
    replays = cfg.path_of("storage.replays")
    print("\n=== battle log probe ===")
    print(f"showdown root : {ps_root}")
    print(f"logs dir      : {logs}  exists={logs.exists()}")

    cfgjs = ps_root / "config" / "config.js"
    if cfgjs.exists():
        txt = cfgjs.read_text(errors="ignore")
        for key in ("logchallenges", "loguserstats", "logchat"):
            hits = [l.strip() for l in txt.splitlines()
                    if key in l and not l.strip().startswith("//")]
            print(f"  {key:<14} {hits or 'NOT SET'}")
    else:
        print("  config.js missing")

    total = 0
    if logs.exists():
        for p_ in sorted(logs.rglob("battle-*"))[:10]:
            print(f"  found: {p_.relative_to(logs)}")
        total = sum(1 for _ in logs.rglob("battle-*"))
    print(f"battle log files: {total}")

    n_rep = sum(1 for _ in replays.rglob("*")) if replays.exists() else 0
    print(f"replay files    : {n_rep}  ({replays})")

    if total == 0 and n_rep == 0:
        print("\nNo battle artefacts at all. Per-Pokemon telemetry cannot work.")
        print("Fix: ensure config/config.js contains  exports.logchallenges = true;")
        print("then RESTART the server (a running server will not pick it up).")
        return 1
    if total == 0:
        print("\nNo server logs, but replays exist - telemetry will use those.")
    print("\nOK")
    return 0
