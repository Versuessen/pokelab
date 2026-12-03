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

# Engines: --full = foulplay,metamon. Or pick: --engines metamon
ENGINES=""
ENGINE_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --full) ENGINES="foulplay,metamon"
            # gen 9 (Tera) and Champions (Mega) need separate poke-engine builds
            ENGINE_ARGS+=(--foulplay-feature terastallization,champions); shift ;;
    --engines) ENGINES="${2//core/}"; shift 2 ;;
    --foulplay-feature|--metamon-torch) ENGINE_ARGS+=("$1" "$2"); shift 2 ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
done
ENGINES="$(echo "$ENGINES" | sed 's/^,*//; s/,*$//; s/,,*/,/g')"

# Package-manager hint for whatever is missing (native Linux is a first-class
# path: Fedora/RHEL, Debian/Ubuntu, Arch, openSUSE, macOS).
pkg_hint () {
  if command -v dnf >/dev/null 2>&1; then echo "sudo dnf install -y $1"
  elif command -v apt-get >/dev/null 2>&1; then echo "sudo apt-get install -y $2"
  elif command -v pacman >/dev/null 2>&1; then echo "sudo pacman -S --needed $3"
  elif command -v zypper >/dev/null 2>&1; then echo "sudo zypper install -y $1"
  elif command -v brew >/dev/null 2>&1; then echo "brew install $4"
  else echo "install: $1"; fi
}

step "Checking prerequisites"

if ! command -v python3 >/dev/null 2>&1; then
  err "python3 not found: $(pkg_hint python3 'python3 python3-venv' python python)"; exit 1
fi
PYV=$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')
ok "python3 $PYV"
python3 -c 'import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)' || {
  err "Python 3.10+ required"; exit 1; }
python3 -c 'import venv, ensurepip' 2>/dev/null || {
  err "python venv support missing: $(pkg_hint python3 python3-venv python python)"; exit 1; }

if command -v node >/dev/null 2>&1; then
  ok "node $(node --version)"
else
  err "node not found: $(pkg_hint 'nodejs npm' 'nodejs npm' 'nodejs npm' node) (Node 20+)"
  exit 1
fi

command -v git >/dev/null 2>&1 || { err "git not found: $(pkg_hint git git git git)"; exit 1; }
command -v npm >/dev/null 2>&1 || { err "npm not found: $(pkg_hint npm npm npm node)"; exit 1; }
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

step "Damage calculator (@smogon/calc, team generators)"
pushd pokelab/js >/dev/null
if [[ -d node_modules/@smogon/calc ]]; then
  ok "@smogon/calc present"
else
  npm install --no-audit --no-fund && ok "@smogon/calc installed" \
    || warn "@smogon/calc did not install; generators fall back to a cohesion-only pre-filter"
fi
popd >/dev/null

step "Directories"
mkdir -p teams/mine teams/meta data/replays data/worker_logs data/usage reports config
ok "project directories ready"

if [[ -n "$ENGINES" ]]; then
  bash setup/install-engines.sh --engines "$ENGINES" "${ENGINE_ARGS[@]}" \
    || warn "some optional engines did not install (PokeLab still works with 'scripted')"
fi

step "Verifying"
python pokelab.py --doctor || true

echo
ok "Setup complete."
echo
echo "  Start PokeLab:   source .venv/bin/activate && python pokelab.py"
[[ -z "$ENGINES" ]] && echo "  Optional engines: bash setup/setup.sh --full   (foul-play + Metamon)"
echo
