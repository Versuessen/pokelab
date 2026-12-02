#!/usr/bin/env bash
# PokeLab: unattended all-in-WSL install.
#
# Normally invoked by the GUI installer, but works standalone:
#   bash setup/setup-wsl.sh --yes --engines core
#   bash setup/setup-wsl.sh --yes --engines core,foulplay --target ~/pokelab
#
# Emits PROGRESS:<pct>:<message> lines that the installer parses for its
# progress bar. Harmless when run by hand.

set -uo pipefail

TARGET="$HOME/pokelab"
ENGINES="core"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --yes|-y)   shift ;;
    --target)   TARGET="$2"; shift 2 ;;
    --engines)  ENGINES="$2"; shift 2 ;;
    --src)      SRC="$2"; shift 2 ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
done

# The installer passes --target '~/pokelab'. Inside single quotes bash does NOT
# expand the tilde, which would create a directory literally named "~".
# WSL appends the whole Windows PATH. Without this, a missing Linux tool
# silently resolves to the Windows .exe/.cmd through interop -- which is how
# `npm install` ends up running Windows npm against \\wsl.localhost UNC paths.
export PATH="$(echo "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd: -)"

TARGET="${TARGET/#\~/$HOME}"
SRC="${SRC/#\~/$HOME}"

GREEN='\033[0;32m'; RED='\033[0;31m'; YEL='\033[1;33m'; CYA='\033[0;36m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[ok]${NC}   $*"; }
warn() { echo -e "${YEL}[warn]${NC} $*"; }
err()  { echo -e "${RED}[fail]${NC} $*"; }
step() { echo; echo -e "${CYA}=== $* ===${NC}"; }
prog() { echo "PROGRESS:$1:$2"; }

want() { [[ ",$ENGINES," == *",$1,"* ]]; }

FAILED_OPTIONAL=()

# ---------------------------------------------------------------- checks
prog 2 "Checking environment"
step "Environment"

if ! grep -qi microsoft /proc/version 2>/dev/null; then
  err "Not running inside WSL. Use setup/setup.sh on native Linux/macOS."
  echo "INSTALL_RESULT:FAILED"
  exit 1
fi
ok "running inside WSL ($(lsb_release -ds 2>/dev/null || echo Linux))"
ok "engines requested: $ENGINES"
ok "target: $TARGET"

# ---------------------------------------------------------------- copy
prog 5 "Copying project into the Linux filesystem"
step "Project files"

if [[ "$(readlink -f "$SRC")" != "$(readlink -f "$TARGET")" ]]; then
  mkdir -p "$TARGET"
  # Exclude any Windows-built venv: its binaries cannot run on Linux.
  tar -C "$SRC" \
      --exclude='.venv' --exclude='__pycache__' --exclude='*.pyc' \
      --exclude='external' --exclude='lab.sqlite' \
      -cf - . | tar -C "$TARGET" -xf -
  ok "copied project to $TARGET"
else
  ok "already in place at $TARGET"
fi
cd "$TARGET" || { err "cannot enter $TARGET"; echo "INSTALL_RESULT:FAILED"; exit 1; }
rm -rf .venv

# ---------------------------------------------------------------- apt
prog 10 "Installing system packages"
step "System packages"

export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -qq 2>&1 | sed 's/^/  /'
sudo apt-get install -y -qq \
    python3 python3-venv python3-dev python3-pip python3-tk \
    build-essential curl git pkg-config libssl-dev sqlite3 ca-certificates \
    2>&1 | sed 's/^/  /'
ok "apt packages installed"

if python3 -c "import tkinter" 2>/dev/null; then
  ok "tkinter importable (the control hub needs this)"
else
  err "tkinter still missing after install"
  echo "INSTALL_RESULT:FAILED"
  exit 1
fi

PYV="$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
ok "python $PYV"
if ! python3 -c 'import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)'; then
  err "Python 3.10+ required, found $PYV"
  echo "INSTALL_RESULT:FAILED"
  exit 1
fi

# ---------------------------------------------------------------- node
prog 20 "Installing Node.js"
step "Node.js (Linux build - separate from your Windows Node)"

NODE_OK=0
if command -v node >/dev/null 2>&1; then
  NMAJ="$(node -v | tr -d 'v' | cut -d. -f1)"
  [[ "$NMAJ" -ge 18 ]] && NODE_OK=1
fi
if [[ $NODE_OK -eq 0 ]]; then
  export NVM_DIR="$HOME/.nvm"
  [[ -d "$NVM_DIR" ]] || curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
  # shellcheck disable=SC1091
  [[ -s "$NVM_DIR/nvm.sh" ]] && . "$NVM_DIR/nvm.sh"
  nvm install 22 >/dev/null 2>&1
  nvm use 22 >/dev/null 2>&1
  nvm alias default 22 >/dev/null 2>&1
fi
NODE_BIN="$(command -v node 2>/dev/null || true)"
# nvm exports PATH from ~/.bashrc, which Ubuntu skips for NON-INTERACTIVE
# shells. Anything the app spawns would therefore not find node. Link it
# system-wide so it is visible regardless of how the shell was started.
if [[ -n "$NODE_BIN" && "$NODE_BIN" == *".nvm"* ]]; then
  sudo ln -sf "$NODE_BIN" /usr/local/bin/node 2>/dev/null && ok "linked node -> /usr/local/bin/node"
  NPM_BIN="$(dirname "$NODE_BIN")/npm"
  [[ -f "$NPM_BIN" ]] && sudo ln -sf "$NPM_BIN" /usr/local/bin/npm 2>/dev/null
  NPX_BIN="$(dirname "$NODE_BIN")/npx"
  [[ -f "$NPX_BIN" ]] && sudo ln -sf "$NPX_BIN" /usr/local/bin/npx 2>/dev/null
  NODE_BIN="/usr/local/bin/node"
fi
# npm must exist on the Linux side too, or Showdown's build step falls through
# to Windows npm and produces an unusable node_modules.
if ! command -v npm >/dev/null 2>&1 || [[ "$(command -v npm)" == /mnt/* ]]; then
  warn "no Linux npm found - installing (Windows npm cannot build WSL files)"
  NPM_BESIDE="$(dirname "${NODE_BIN:-/usr/bin/node}")/npm"
  if [[ -x "$NPM_BESIDE" ]]; then
    sudo ln -sf "$NPM_BESIDE" /usr/local/bin/npm 2>/dev/null
  else
    sudo apt-get install -y -qq npm 2>&1 | sed 's/^/  /'
  fi
fi
NPM_BIN="$(command -v npm 2>/dev/null || true)"
if [[ -z "$NPM_BIN" || "$NPM_BIN" == /mnt/* ]]; then
  err "no usable Linux npm (found: ${NPM_BIN:-none}). Install with: sudo apt install -y npm"
  echo "INSTALL_RESULT:FAILED"; exit 1
fi
ok "node $(node -v 2>/dev/null || echo '??') at ${NODE_BIN:-unknown}"
ok "npm  $(npm -v 2>/dev/null || echo '??') at $NPM_BIN"

# ---------------------------------------------------------------- pokelab venv
prog 30 "Creating PokeLab environment"
step "PokeLab Python environment"

python3 -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip wheel --quiet
pip install -r requirements.txt --quiet && ok "PokeLab dependencies installed"

# ---------------------------------------------------------------- showdown
prog 40 "Installing Pokemon Showdown server"
step "Pokemon Showdown"

mkdir -p external
if [[ ! -d external/pokemon-showdown/.git ]]; then
  git clone --depth 1 https://github.com/smogon/pokemon-showdown.git \
      external/pokemon-showdown 2>&1 | sed 's/^/  /'
fi
pushd external/pokemon-showdown >/dev/null || exit 1
if [[ ! -d node_modules ]]; then
  prog 48 "Installing Showdown npm dependencies (a few minutes)"
  npm install --no-audit --no-fund 2>&1 | tail -5 | sed 's/^/  /'
fi
[[ -f config/config.js ]] || cp config/config-example.js config/config.js
grep -q "exports.logchallenges = true" config/config.js || \
  printf '\n// added by pokelab: battle logs are the telemetry source\nexports.logchallenges = true;\n' >> config/config.js
popd >/dev/null || exit 1
ok "Showdown installed, battle logging enabled"

# ---------------------------------------------------------------- foul-play
MM_PY=""
FP_PY=""

if want foulplay; then
  prog 58 "Installing foul-play (Rust build, 5-20 min)"
  step "foul-play + poke-engine"
  if ! command -v cargo >/dev/null 2>&1; then
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y >/dev/null 2>&1
    # shellcheck disable=SC1091
    [[ -s "$HOME/.cargo/env" ]] && . "$HOME/.cargo/env"
  fi
  if command -v cargo >/dev/null 2>&1; then
    ok "rust $(rustc --version 2>/dev/null | awk '{print $2}')"
    [[ -d external/foul-play/.git ]] || \
      git clone --depth 1 https://github.com/pmariglia/foul-play.git external/foul-play 2>&1 | sed 's/^/  /'
    python3 -m venv external/foul-play/.venv-foulplay
    FP_PY="$TARGET/external/foul-play/.venv-foulplay/bin/python"
    "$FP_PY" -m pip install --upgrade pip --quiet
    "$FP_PY" -m pip install -r external/foul-play/requirements.txt --quiet
    prog 65 "Building poke-engine for gen9 (this is the slow part)"
    # Default build is GEN 4. Without these exact flags you get a gen4 engine
    # that plays gen9 badly and never errors.
    "$FP_PY" -m pip uninstall -y poke-engine --quiet 2>/dev/null
    if "$FP_PY" -m pip install --force-reinstall --no-cache-dir poke-engine \
         --config-settings="build-args=--features poke-engine/gen9 --no-default-features" \
         2>&1 | tail -3 | sed 's/^/  /'; then
      ok "poke-engine built for gen9"
    else
      warn "poke-engine build failed - foul-play will be unavailable"
      FAILED_OPTIONAL+=("foul-play")
      FP_PY=""
    fi
  else
    warn "rust unavailable - skipping foul-play"
    FAILED_OPTIONAL+=("foul-play")
  fi
fi

# ---------------------------------------------------------------- metamon

# ---------------------------------------------------------------- config
prog 92 "Writing configuration"
step "Configuration"

mkdir -p config teams/mine teams/meta data reports
python3 - "$MM_PY" "$FP_PY" "$TARGET" "${NODE_BIN:-}" <<'PY'
import sys, pathlib, yaml
mm, fp, target, node_bin = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
p = pathlib.Path("config/current.yaml")
cfg = yaml.safe_load(p.read_text()) if p.exists() else {}
eng = cfg.setdefault("engines", {})
if mm:
    eng.setdefault("metamon", {})["python"] = mm
    eng["metamon"]["cache_dir"] = target + "/data/metamon-cache"
if fp:
    eng.setdefault("foulplay", {})["python"] = fp
srv = cfg.setdefault("server", {})
srv["host"] = "localhost"
srv["auto_start"] = True
if node_bin:
    srv["node_bin"] = node_bin
p.write_text(yaml.safe_dump(cfg, sort_keys=False))
print("  wrote config/current.yaml")
PY
ok "configuration written"

# ---------------------------------------------------------------- verify
prog 96 "Verifying"
step "Verification"
python pokelab.py --doctor 2>&1 | sed 's/^/  /' || true
if want metamon && [[ -n "$MM_PY" ]]; then
  python pokelab.py --probe-metamon 2>&1 | tail -20 | sed 's/^/  /' || true
fi

chmod +x start-pokelab.sh setup/*.sh 2>/dev/null

prog 100 "Done"
step "Complete"
if [[ ${#FAILED_OPTIONAL[@]} -gt 0 ]]; then
  warn "optional components that did not install: ${FAILED_OPTIONAL[*]}"
  warn "PokeLab still works - the scripted engine needs none of them."
fi
ok "PokeLab installed at $TARGET"
echo "INSTALL_PATH:$TARGET"
echo "INSTALL_RESULT:SUCCESS"
