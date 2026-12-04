#!/usr/bin/env bash
# Install / repair PokeLab's optional engines. Shared by setup.sh (native Linux)
# and setup-wsl.sh (Windows -> WSL), so both paths install engines identically.
#
#   bash setup/install-engines.sh --engines foulplay,metamon
#   bash setup/install-engines.sh --engines foulplay --foulplay-feature champions
#   bash setup/install-engines.sh --engines metamon --metamon-torch rocm --force
#
# Options
#   --engines LIST          comma list: foulplay, metamon
#   --target DIR            PokeLab root (default: this checkout)
#   --foulplay-feature F    poke-engine cargo feature(s), comma list (default: terastallization
#                           = gen 9 with Tera; 'champions' for Champions formats;
#                           genN for older gens). Plain 'gen9' = NO Tera.
#   --metamon-torch KIND    cpu (default) | rocm | cuda
#   --force                 recreate the engine's venv even if it imports fine
#
# Emits PROGRESS:<pct>:<msg> lines (parsed by the Windows installer GUI).
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENGINES=""
FP_FEATURE="terastallization"
MM_TORCH="cpu"
FORCE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --engines) ENGINES="$2"; shift 2 ;;
    --target) ROOT="${2/#\~/$HOME}"; shift 2 ;;
    --foulplay-feature) FP_FEATURE="$2"; shift 2 ;;
    --metamon-torch) MM_TORCH="$2"; shift 2 ;;
    --force) FORCE=1; shift ;;
    *) echo "unknown option: $1"; exit 2 ;;
  esac
done
cd "$ROOT" || exit 1

G='\033[0;32m'; Y='\033[1;33m'; R='\033[0;31m'; N='\033[0m'
ok(){ echo -e "${G}[ok]${N}   $*"; }; warn(){ echo -e "${Y}[warn]${N} $*"; }
err(){ echo -e "${R}[fail]${N} $*"; }; step(){ echo; echo "=== $* ==="; }
prog(){ echo "PROGRESS:$1:$2"; }
want(){ [[ ",$ENGINES," == *",$1,"* ]]; }

PL_PY="$ROOT/.venv/bin/python"
[[ -x "$PL_PY" ]] || { err "PokeLab venv missing ($PL_PY). Run setup first."; exit 1; }
FAILED=()

# uv gives us a specific Python version on any distro (Fedora 44 ships 3.14,
# Ubuntu 24.04 ships 3.12; Metamon needs <= 3.11). It installs into PokeLab's
# own venv, so nothing system-wide changes.
ensure_uv () {
  # The desktop app passes its bundled uv; the CLI installs uv into PokeLab's venv.
  if [[ -n "${POKELAB_UV:-}" ]] && "$POKELAB_UV" --version >/dev/null 2>&1; then
    UV="$POKELAB_UV"; return 0
  fi
  if ! "$ROOT/.venv/bin/uv" --version >/dev/null 2>&1; then
    "$PL_PY" -m pip install --quiet uv || return 1
  fi
  UV="$ROOT/.venv/bin/uv"
}

set_cfg () {   # set_cfg dotted.key value   (value parsed as YAML)
  "$PL_PY" - "$1" "$2" <<'PY'
import sys, pathlib, yaml
key, val = sys.argv[1], yaml.safe_load(sys.argv[2])
p = pathlib.Path("config/current.yaml")
cfg = (yaml.safe_load(p.read_text()) if p.exists() else None) or {}
node = cfg
parts = key.split(".")
for k in parts[:-1]:
    if not isinstance(node.get(k), dict):   # missing or null: create it in place
        node[k] = {}
    node = node[k]
node[parts[-1]] = val
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(yaml.safe_dump(cfg, sort_keys=False))
print(f"  config: {key} = {val!r}")
PY
}

# Several poke-engine builds: install each in its own venv, one at a time.
if want foulplay && [[ "$FP_FEATURE" == *,* ]]; then
  RC_FP=0
  for f in ${FP_FEATURE//,/ }; do
    bash "${BASH_SOURCE[0]}" --engines foulplay --foulplay-feature "$f" --target "$ROOT" \
      $([[ $FORCE -eq 1 ]] && echo --force) || RC_FP=1
  done
  [[ $RC_FP -ne 0 ]] && FAILED+=("foul-play (some builds)")
  ENGINES="$(echo ",$ENGINES," | sed 's/,foulplay,/,/g')"
fi

# ---------------------------------------------------------------- foul-play
if want foulplay; then
  prog 60 "Installing foul-play ($FP_FEATURE build, 5-20 min)"
  step "foul-play + poke-engine ($FP_FEATURE)"
  if ! command -v cargo >/dev/null 2>&1; then
    [[ -s "$HOME/.cargo/env" ]] && . "$HOME/.cargo/env"
  fi
  if ! command -v cargo >/dev/null 2>&1; then
    echo "  installing Rust (rustup, user-local)"
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y >/dev/null 2>&1
    [[ -s "$HOME/.cargo/env" ]] && . "$HOME/.cargo/env"
  fi
  if command -v cargo >/dev/null 2>&1; then
    ok "rust $(rustc --version 2>/dev/null | awk '{print $2}')"
    mkdir -p external
    [[ -d external/foul-play/.git ]] || \
      git clone --depth 1 https://github.com/pmariglia/foul-play.git external/foul-play 2>&1 | sed 's/^/  /'
    # One venv per poke-engine feature: a build is gen-specific, and gen9ou and
    # Champions need different builds.
    VENV="external/foul-play/.venv-foulplay"
    [[ "$FP_FEATURE" != "terastallization" ]] && VENV="external/foul-play/.venv-foulplay-$FP_FEATURE"
    FP_PY="$ROOT/$VENV/bin/python"
    if [[ $FORCE -eq 1 ]]; then rm -rf "$VENV"; fi
    SYS_PY="$(command -v python3)"
    if ! "$SYS_PY" -c 'import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)'; then
      ensure_uv && "$UV" python install 3.12 >/dev/null 2>&1 && SYS_PY="$("$UV" python find 3.12)"
      ok "using Python $("$SYS_PY" -c 'import sys;print(sys.version.split()[0])') for foul-play"
    fi
    # python3 -m venv needs python3-venv on Debian/Ubuntu; uv works everywhere.
    if [[ ! -x "$FP_PY" ]] && ! "$SYS_PY" -m venv "$VENV" >/dev/null 2>&1; then
      rm -rf "$VENV"
      ensure_uv && "$UV" venv -q --seed --python 3.12 "$VENV"
    fi
    "$FP_PY" -m pip install --upgrade pip --quiet
    # Install foul-play's requirements WITHOUT poke-engine first, then build
    # poke-engine at the exact version foul-play pins, with our feature.
    grep -v '^poke-engine' external/foul-play/requirements.txt > /tmp/pokelab-fp-req.txt
    "$FP_PY" -m pip install --quiet -r /tmp/pokelab-fp-req.txt
    PE_VER="$(grep -oE 'poke-engine==[0-9.]+' external/foul-play/requirements.txt | head -1)"
    PE_VER="${PE_VER:-poke-engine}"
    prog 66 "Building $PE_VER with feature $FP_FEATURE (the slow part)"
    "$FP_PY" -m pip uninstall -y poke-engine --quiet 2>/dev/null
    if "$FP_PY" -m pip install --force-reinstall --no-cache-dir "$PE_VER" \
         --config-settings="build-args=--features poke-engine/$FP_FEATURE --no-default-features" \
         2>&1 | tail -3 | sed 's/^/  /' && (cd external/foul-play && "$FP_PY" -c 'import fp, poke_engine'); then
      ok "$PE_VER built with feature $FP_FEATURE"
      echo "$FP_FEATURE" > "$VENV/.pokelab-engine-feature"
      # Every build is registered; PokeLab picks the one the format needs.
      set_cfg "engines.foulplay.builds.$FP_FEATURE" "$FP_PY"
      if [[ "$FP_FEATURE" == "terastallization" ]]; then
        set_cfg engines.foulplay.python "$FP_PY"
        set_cfg engines.foulplay.engine_feature "$FP_FEATURE"
      fi
    else
      warn "poke-engine build failed - foul-play will be unavailable"
      FAILED+=("foul-play")
    fi
  else
    warn "Rust unavailable - skipping foul-play"
    FAILED+=("foul-play")
  fi
fi

# ---------------------------------------------------------------- metamon
if want metamon; then
  prog 75 "Installing Metamon (PyTorch, a few GB)"
  step "Metamon (humanlike engine)"
  if ensure_uv; then
    mkdir -p external
    [[ -d external/metamon/.git ]] || \
      git clone --depth 1 https://github.com/UT-Austin-RPL/metamon.git external/metamon 2>&1 | sed 's/^/  /'
    VENV="external/metamon/.venv-metamon"
    MM_PY="$ROOT/$VENV/bin/python"
    if [[ $FORCE -eq 1 ]]; then rm -rf "$VENV"; fi
    # amago calls random.randint(1e10) with a float, which Python 3.12+
    # rejects, so Metamon must run on 3.11 regardless of the system Python.
    if [[ -x "$MM_PY" ]] && ! "$MM_PY" -c 'import sys; sys.exit(0 if sys.version_info[:2] <= (3,11) else 1)'; then
      warn "existing Metamon venv is Python 3.12+ - recreating with 3.11"
      rm -rf "$VENV"
    fi
    "$UV" python install 3.11 >/dev/null 2>&1
    [[ -x "$MM_PY" ]] || "$UV" venv -q --python 3.11 "$VENV"
    case "$MM_TORCH" in
      rocm) TORCH_INDEX="https://download.pytorch.org/whl/rocm6.4" ;;
      cuda) TORCH_INDEX="" ;;
      *)    TORCH_INDEX="https://download.pytorch.org/whl/cpu" ;;
    esac
    prog 80 "Installing PyTorch ($MM_TORCH)"
    if [[ -n "$TORCH_INDEX" ]]; then
      "$UV" pip install -q --python "$MM_PY" torch --index-url "$TORCH_INDEX"
    else
      "$UV" pip install -q --python "$MM_PY" torch
    fi
    prog 86 "Installing Metamon + amago"
    if "$UV" pip install -q --python "$MM_PY" -e external/metamon && "$MM_PY" -c 'import metamon, amago'; then
      ok "Metamon installed ($("$MM_PY" -c 'import sys;print(sys.version.split()[0])'), torch $MM_TORCH)"
      mkdir -p data/metamon-cache
      set_cfg engines.metamon.python "$MM_PY"
      set_cfg engines.metamon.cache_dir "$ROOT/data/metamon-cache"
      "$PL_PY" pokelab.py --probe-metamon 2>&1 | sed 's/^/  /' || true
    else
      warn "Metamon install failed"
      FAILED+=("metamon")
    fi
  else
    warn "could not install uv - skipping Metamon"
    FAILED+=("metamon")
  fi
fi

if [[ ${#FAILED[@]} -gt 0 ]]; then
  warn "engines that did not install: ${FAILED[*]}"
  exit 3
fi
exit 0
