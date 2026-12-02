#!/usr/bin/env bash
# PokeLab automated setup — Linux / macOS / WSL2
# Safe to re-run: every step is idempotent.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

GREEN='\033[0;32m'; RED='\033[0;31m'; YEL='\033[1;33m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[ok]${NC}   $*"; }
warn() { echo -e "${YEL}[warn]${NC} $*"; }
err()  { echo -e "${RED}[fail]${NC} $*"; }
step() { echo; echo "=== $* ==="; }

FULL=0
[[ "${1:-}" == "--full" ]] && FULL=1

step "Checking prerequisites"

if ! command -v python3 >/dev/null 2>&1; then
  err "python3 not found. Install Python 3.11 or 3.12 and re-run."; exit 1
fi
PYV=$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')
ok "python3 $PYV"
python3 -c 'import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)' || {
  err "Python 3.10+ required (3.11 or 3.12 recommended)"; exit 1; }

if command -v node >/dev/null 2>&1; then
  ok "node $(node --version)"
else
  err "node not found. Install Node 20 or 22 LTS from https://nodejs.org and re-run."
  exit 1
fi

command -v git >/dev/null 2>&1 || { err "git not found"; exit 1; }
ok "git $(git --version | awk '{print $3}')"

step "Python virtual environment"
if [[ ! -d .venv ]]; then
  python3 -m venv .venv && ok "created .venv"
else
  ok ".venv already exists"
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip wheel --quiet
python -m pip install -r requirements.txt --quiet && ok "installed python dependencies"

step "Pokemon Showdown server"
mkdir -p external
if [[ ! -d external/pokemon-showdown/.git ]]; then
  git clone --depth 1 https://github.com/smogon/pokemon-showdown.git \
      external/pokemon-showdown && ok "cloned pokemon-showdown"
else
  ok "pokemon-showdown already cloned"
fi
pushd external/pokemon-showdown >/dev/null
if [[ ! -d node_modules ]]; then
  echo "running npm install (a few minutes)..."
  npm install --no-audit --no-fund && ok "npm dependencies installed"
else
  ok "npm dependencies present"
fi
if [[ ! -f config/config.js ]]; then
  cp config/config-example.js config/config.js && ok "created config/config.js"
fi
if ! grep -q "exports.logchallenges = true" config/config.js; then
  printf '\n// added by pokelab: battle logs are our telemetry source\nexports.logchallenges = true;\n' \
    >> config/config.js
  ok "enabled logchallenges"
else
  ok "logchallenges already enabled"
fi
popd >/dev/null

step "Directories"
mkdir -p teams/mine teams/meta data/replays data/worker_logs data/usage reports config
ok "project directories ready"

if [[ $FULL -eq 1 ]]; then
  step "Optional engine: foul-play (MCTS, needs Rust)"
  if command -v cargo >/dev/null 2>&1; then
    if [[ ! -d external/foul-play/.git ]]; then
      git clone --depth 1 https://github.com/pmariglia/foul-play.git external/foul-play \
        && ok "cloned foul-play"
    fi
    python3 -m venv external/foul-play/.venv-foulplay
    external/foul-play/.venv-foulplay/bin/pip install --upgrade pip --quiet
    external/foul-play/.venv-foulplay/bin/pip install -r external/foul-play/requirements.txt --quiet \
      && ok "foul-play dependencies installed"
    echo "Building poke-engine for gen9 (5-20 min)..."
    external/foul-play/.venv-foulplay/bin/pip uninstall -y poke-engine --quiet 2>/dev/null
    external/foul-play/.venv-foulplay/bin/pip install -v --force-reinstall --no-cache-dir \
      poke-engine --config-settings="build-args=--features poke-engine/gen9 --no-default-features" \
      && ok "poke-engine built for gen9" \
      || warn "poke-engine build failed — see docs, foul-play will be unavailable"
    echo
    echo "Set this in PokeLab Settings -> foul-play python:"
    echo "  $ROOT/external/foul-play/.venv-foulplay/bin/python"
  else
    warn "cargo not found — skipping foul-play. Install Rust from https://rustup.rs first."
  fi


fi

step "Verifying"
python pokelab.py --doctor || true

echo
ok "Setup complete."
echo
echo "  Start PokeLab:   source .venv/bin/activate && python pokelab.py"
[[ $FULL -eq 0 ]] && echo "  Optional engines: bash setup/setup.sh --full"
echo
