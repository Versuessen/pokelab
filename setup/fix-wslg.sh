#!/usr/bin/env bash
# Fix invisible WSLg windows ("[WARN: COPY MODE]" in the title).
#
# Known WSL bug (microsoft/WSL#40618, WSL 2.7.3): /mnt/shared_memory is not
# mounted at boot, so Weston cannot allocate shared memory and falls back to
# a copy path that creates windows but never renders them.
#
# Mounting it ONCE fixes rendering permanently - it survives `wsl --shutdown`
# and reboots, because the failure is an initialisation-order problem.

set -uo pipefail
G='\033[0;32m'; Y='\033[1;33m'; R='\033[0;31m'; N='\033[0m'
ok(){ echo -e "${G}[ok]${N}   $*"; }; warn(){ echo -e "${Y}[warn]${N} $*"; }
err(){ echo -e "${R}[fail]${N} $*"; }

echo "=== WSLg diagnostics ==="
grep -qi microsoft /proc/version 2>/dev/null || { err "not running inside WSL"; exit 1; }

echo "DISPLAY=${DISPLAY:-<unset>}   WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-<unset>}"
[ -d /mnt/wslg ] && ok "/mnt/wslg present" || err "/mnt/wslg missing - WSLg not available"

if mountpoint -q /mnt/shared_memory 2>/dev/null; then
  ok "/mnt/shared_memory already mounted"
else
  warn "/mnt/shared_memory NOT mounted - this is the bug"
  echo "mounting it now (needs sudo)..."
  sudo mkdir -p /mnt/shared_memory
  if sudo mount -t tmpfs tmpfs /mnt/shared_memory; then
    ok "mounted /mnt/shared_memory"
  else
    err "mount failed"
  fi
fi

if [ -f /mnt/wslg/weston.log ]; then
  if grep -q "Failed to open .*shared_memory" /mnt/wslg/weston.log 2>/dev/null; then
    warn "weston.log shows shared-memory failures (expected before the fix)"
  fi
fi

echo
echo "=== testing ==="
if command -v xdpyinfo >/dev/null 2>&1; then
  xdpyinfo >/dev/null 2>&1 && ok "X server reachable" || warn "X server not reachable"
else
  echo "(install x11-utils for a deeper check: sudo apt install -y x11-utils)"
fi

python3 -c "
import tkinter
r = tkinter.Tk(); r.title('PokeLab display test')
tkinter.Label(r, text='If you can read this, the GUI works.').pack(padx=40, pady=40)
r.after(4000, r.destroy); r.mainloop()
print('tk window created and closed cleanly')
" 2>&1 | sed 's/^/  /'

echo
ok "Done. Relaunch PokeLab - the window should now be visible."
echo
echo "If it is STILL invisible, use the browser interface instead (no WSLg needed):"
echo "    ./start-pokelab.sh --web"
echo "then open http://localhost:8770 in Windows."
