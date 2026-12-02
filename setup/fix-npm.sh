#!/usr/bin/env bash
# Repair a Pokemon Showdown install that was built with WINDOWS npm.
#
# WSL appends the Windows PATH. If Linux npm is missing, `npm` silently
# resolves to npm.cmd on the Windows side, which then operates on WSL files
# through \\wsl.localhost UNC paths and fails:
#     "UNC paths are not supported.  Defaulting to Windows directory."
# The half-written node_modules left behind breaks every later start.

set -uo pipefail
G='\033[0;32m'; Y='\033[1;33m'; R='\033[0;31m'; N='\033[0m'
ok(){ echo -e "${G}[ok]${N}   $*"; }; warn(){ echo -e "${Y}[warn]${N} $*"; }
err(){ echo -e "${R}[fail]${N} $*"; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PS_DIR="$ROOT/external/pokemon-showdown"

# Linux-only PATH for everything below.
CLEAN_PATH="$(echo "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd: -)"
export PATH="$CLEAN_PATH"

echo "=== diagnosis ==="
WHICH_NPM="$(command -v npm 2>/dev/null || true)"
WHICH_NODE="$(command -v node 2>/dev/null || true)"
echo "node: ${WHICH_NODE:-<none>}"
echo "npm : ${WHICH_NPM:-<none>}"

RAW_NPM="$(PATH="$(getconf PATH):/usr/local/bin:$HOME/.nvm/versions/node/*/bin" command -v npm 2>/dev/null || true)"
if command -v npm >/dev/null 2>&1 && [[ "$(command -v npm)" == /mnt/* ]]; then
  err "npm resolves to a WINDOWS binary: $(command -v npm)"
fi

if [[ -z "$WHICH_NODE" ]]; then
  err "no Linux node found. Install one:  sudo apt install -y nodejs"
  exit 1
fi

if [[ -z "$WHICH_NPM" ]]; then
  warn "no Linux npm found - this is the bug"
  echo "installing npm..."
  # Prefer the npm that ships beside node (nvm), else apt.
  NPM_BESIDE="$(dirname "$WHICH_NODE")/npm"
  if [[ -x "$NPM_BESIDE" ]]; then
    sudo ln -sf "$NPM_BESIDE" /usr/local/bin/npm && ok "linked $NPM_BESIDE -> /usr/local/bin/npm"
  else
    sudo apt-get update -qq && sudo apt-get install -y -qq npm && ok "installed npm via apt"
  fi
  export PATH="/usr/local/bin:$PATH"
  WHICH_NPM="$(command -v npm 2>/dev/null || true)"
fi

[[ -n "$WHICH_NPM" ]] || { err "still no Linux npm; cannot continue"; exit 1; }
[[ "$WHICH_NPM" == /mnt/* ]] && { err "npm is still the Windows one: $WHICH_NPM"; exit 1; }
ok "using npm: $WHICH_NPM ($(npm --version 2>/dev/null))"
ok "using node: $WHICH_NODE ($(node --version 2>/dev/null))"

echo
echo "=== repairing Showdown ==="
[[ -d "$PS_DIR" ]] || { err "$PS_DIR not found"; exit 1; }
cd "$PS_DIR"

if [[ -d node_modules ]]; then
  echo "removing node_modules built by Windows npm (this can take a minute)..."
  rm -rf node_modules
  ok "removed node_modules"
fi
rm -rf "$HOME/.npm/_cacache/tmp" 2>/dev/null

# NODE_OPTIONS in the environment makes npm emit a config warning and can break builds.
unset NODE_OPTIONS

echo "installing dependencies with Linux npm..."
if npm install --no-audit --no-fund; then
  ok "npm install completed"
else
  err "npm install failed - see output above"
  exit 1
fi

echo
echo "=== verifying ==="
if [[ -d node_modules/esbuild || -d node_modules/@esbuild ]]; then
  ok "esbuild present"
fi
if node build >/dev/null 2>&1; then
  ok "Showdown build succeeded"
else
  warn "build reported an error; trying a direct start test anyway"
fi

timeout 25 node pokemon-showdown start --no-security --port 8099 > /tmp/ps-test.log 2>&1 &
TPID=$!
sleep 12
if grep -qi "listening" /tmp/ps-test.log; then
  ok "server started successfully on the test port"
else
  warn "server did not report listening; last lines:"
  tail -15 /tmp/ps-test.log | sed 's/^/    /'
fi
kill $TPID 2>/dev/null; wait $TPID 2>/dev/null

echo
ok "Done. Press Start server in PokeLab again."
