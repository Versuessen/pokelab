#!/usr/bin/env bash
# One command that runs every repair PokeLab knows about, in order.
#   bash setup/fix-all.sh
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$ROOT"
C='\033[0;36m'; N='\033[0m'
step(){ echo; echo -e "${C}=== $* ===${N}"; }

step "1/5 Node on PATH"        ; bash setup/fix-node-path.sh   || true
step "2/5 Linux npm + Showdown"; bash setup/fix-npm.sh         || true
step "3/5 engine virtualenvs"  ; bash setup/fix-engines.sh     || true
step "4/5 WSLg display"        ; bash setup/fix-wslg.sh        || true
step "5/5 preflight + amago auto-repair"
./.venv/bin/python pokelab.py --repair || true
echo
echo "Diagnostics:"
./.venv/bin/python pokelab.py --doctor || true
./.venv/bin/python pokelab.py --probe-logs || true
