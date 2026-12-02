#!/usr/bin/env bash
# Verify and repair the foul-play / Metamon virtual environments.
#
# Two separate problems this addresses:
#  1. PokeLab used to resolve venv/bin/python through its symlink, which
#     launched the SYSTEM interpreter and hid every venv package. Fixed in
#     code; this script confirms the venvs themselves are sound.
#  2. A partial pip install leaves a venv that exists but cannot import.

#
#   bash setup/fix-engines.sh                     check both, repair imports
#   bash setup/fix-engines.sh --metamon           rebuild Metamon venv (Python 3.11)
#   bash setup/fix-engines.sh --foulplay-feature terastallization|champions|genN
#                                                 rebuild poke-engine for a format
set -uo pipefail
ROOT_EARLY="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
case "${1:-}" in
  --metamon) exec bash "$ROOT_EARLY/setup/install-engines.sh" --engines metamon --force ;;
  --foulplay-feature) exec bash "$ROOT_EARLY/setup/install-engines.sh" --engines foulplay \
                        --foulplay-feature "${2:?feature}" --force ;;
esac
G='\033[0;32m'; Y='\033[1;33m'; R='\033[0;31m'; N='\033[0m'
ok(){ echo -e "${G}[ok]${N}   $*"; }; warn(){ echo -e "${Y}[warn]${N} $*"; }
err(){ echo -e "${R}[fail]${N} $*"; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$(echo "$PATH" | tr ':' '\n' | grep -v '^/mnt/' | paste -sd: -)"

check_venv () {          # name  venv_python  root  import_name
  local NAME="$1" PY="$2" DIR="$3" MOD="$4"
  echo
  echo "=== $NAME ==="
  if [[ ! -x "$PY" ]]; then
    err "interpreter not found: $PY"
    return 1
  fi
  ok "interpreter: $PY"
  echo "  version : $("$PY" --version 2>&1)"
  echo "  prefix  : $("$PY" -c 'import sys; print(sys.prefix)')"
  local BASE; BASE=$("$PY" -c 'import sys; print(sys.base_prefix)')
  if [[ "$("$PY" -c 'import sys; print(sys.prefix)')" == "$BASE" ]]; then
    err "this interpreter is NOT in a virtualenv (prefix == base_prefix)"
    return 1
  fi
  ok "is a virtualenv"

  if ( cd "$DIR" && "$PY" -c "import $MOD" 2>/dev/null ); then
    ok "import $MOD works"
    return 0
  fi
  warn "cannot import $MOD - repairing"
  if [[ "$NAME" == "foul-play" ]]; then
    "$PY" -m pip install --quiet --upgrade pip
    "$PY" -m pip install --quiet -r "$DIR/requirements.txt"
    # dateutil is imported as `dateutil` but the package is python-dateutil
    "$PY" -m pip install --quiet python-dateutil
  else
    # Metamon must run on Python <= 3.11 (amago breaks on 3.12+): rebuild.
    bash "$ROOT/setup/install-engines.sh" --engines metamon --force
  fi
  if ( cd "$DIR" && "$PY" -c "import $MOD" 2>/dev/null ); then
    ok "repaired - import $MOD now works"
  else
    err "still cannot import $MOD"
    ( cd "$DIR" && "$PY" -c "import $MOD" 2>&1 | tail -5 | sed 's/^/    /' )
    return 1
  fi
}

FP_DIR="$ROOT/external/foul-play"
MM_DIR="$ROOT/external/metamon"
FP_PY="$FP_DIR/.venv-foulplay/bin/python"
MM_PY="$MM_DIR/.venv-metamon/bin/python"

RC=0
[[ -d "$FP_DIR" ]] && { check_venv "foul-play" "$FP_PY" "$FP_DIR" "fp" || RC=1; }
if [[ -d "$MM_DIR" ]]; then
  check_venv "metamon" "$MM_PY" "$MM_DIR" "metamon" || RC=1
  if [[ -x "$MM_PY" ]] && ! "$MM_PY" -c 'import sys; sys.exit(0 if sys.version_info[:2] <= (3,11) else 1)'; then
    warn "Metamon venv is Python 3.12+; amago crashes there. Rebuilding with 3.11."
    bash "$ROOT/setup/install-engines.sh" --engines metamon --force || RC=1
  fi
fi
FEAT_FILE="$FP_DIR/.venv-foulplay/.pokelab-engine-feature"
if [[ -d "$FP_DIR/.venv-foulplay" && ! -f "$FEAT_FILE" ]]; then
  warn "foul-play's poke-engine build feature is unknown (v13 built 'gen9' = no Tera)."
  warn "Rebuild for gen 9 with Tera:  bash setup/fix-engines.sh --foulplay-feature terastallization"
fi

echo
echo "=== writing interpreter paths into config ==="
"$ROOT/.venv/bin/python" - "$FP_PY" "$MM_PY" <<'PY'
import sys, pathlib, yaml
fp, mm = sys.argv[1], sys.argv[2]
p = pathlib.Path("config/current.yaml")
cfg = yaml.safe_load(p.read_text()) if p.exists() else {}
eng = cfg.setdefault("engines", {})
if pathlib.Path(fp).exists():
    eng.setdefault("foulplay", {})["python"] = fp
    print(f"  engines.foulplay.python = {fp}")
if pathlib.Path(mm).exists():
    eng.setdefault("metamon", {})["python"] = mm
    print(f"  engines.metamon.python  = {mm}")
p.write_text(yaml.safe_dump(cfg, sort_keys=False))
PY

echo
[[ $RC -eq 0 ]] && ok "engines ready - restart PokeLab and try again" \
                || warn "some engines still broken; see above"
exit $RC
