# Windows & WSL — the honest guide

You hit three separate problems. They have different causes and different fixes.
This is the shortest path out.

---

## TL;DR — do this

```bash
# inside WSL, from wherever you unzipped PokéLab
bash setup/setup-wsl.sh
```

Everything — Showdown server, PokéLab, Metamon — installs **inside WSL**. The GUI
appears on your Windows desktop via WSLg. No boundary to cross, so none of the
three problems can occur.

If you'd rather keep fighting for native Windows, read §4 — it's genuinely
possible and I'll tell you exactly what to try.

---

## 1. "The server on Windows can't be seen from WSL"

**This is not your fault and not a misconfiguration.** It's how WSL2 networking
works by default.

WSL2 runs in a NAT'd virtual network. The forwarding is **one-directional**:

| Direction | Works via `localhost`? |
|---|---|
| Windows → service inside WSL2 | Yes (localhostForwarding, on by default) |
| **WSL2 → service on Windows** | **No** |

So a Showdown server started in PowerShell is invisible to `ws://localhost:8000`
inside WSL. Diagnose it precisely:

```bash
python pokelab.py --probe-network
```

That tests the configured host, the Windows host via your default route, and WSL
loopback, then tells you which one works.

### Three fixes, best first

**A. Run the server inside WSL** (what `setup-wsl.sh` does). One environment,
nothing to forward. Don't also run the Windows-side server — two servers on
port 8000 is its own confusion.

**B. Mirrored networking** — makes `localhost` work in both directions. Needs
Windows 11 22H2+ and WSL 2.0.0+ (check with `wsl --version`). Create or edit
`%UserProfile%\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
memory=16GB
processors=8
```

Then in PowerShell: `wsl --shutdown`, and reopen your WSL terminal.

**C. Reach the Windows host by IP.** In NAT mode the Windows host is your
default gateway:

```bash
ip route show default | awk '{print $3}'     # e.g. 172.28.ND.1
```

Put that in Settings → server host. You'll also need a firewall rule
(PowerShell **as administrator**):

```powershell
New-NetFirewallRule -DisplayName "WSL Showdown" -Direction Inbound `
  -LocalPort 8000 -Protocol TCP -Action Allow
```

Fragile — the IP changes on reboot in NAT mode. Prefer A or B.

---

## 2. "I have to reinstall all the dependencies again"

**Yes. That part is real and unavoidable**, and I should have said so plainly
earlier instead of writing "install it in WSL" as though it were a small step.

A Python venv contains **compiled platform-specific binaries**. `.venv/Scripts/python.exe`
is a Windows executable; Linux cannot run it. PyTorch, numpy and friends ship
entirely different wheels per platform. There is no way to share one venv across
the boundary — not a PokéLab limitation, just how Python packaging works.

What I can do is make it one command instead of a manual slog. `setup-wsl.sh`
installs the whole Linux side unattended.

Note it also installs a **Linux Node**. Your Windows Node isn't usable from WSL
for the same reason. Disk cost is a few hundred MB; Metamon's torch + checkpoints
are the real space consumer (several GB — point `METAMON_CACHE_DIR` somewhere roomy).

---

## 3. "Python rebels against using Linux"

Almost always one of these four:

| Symptom | Cause | Fix |
|---|---|---|
| `python: command not found` | Ubuntu only ships `python3` | Use `python3`, or `sudo apt install python-is-python3` |
| `cannot execute binary file` / venv acts broken | You're using a **Windows-created `.venv`** from inside WSL | `rm -rf .venv` then recreate with `python3 -m venv .venv` |
| `ModuleNotFoundError: No module named 'tkinter'` | Debian splits tkinter out | `sudo apt install python3-tk` |
| Everything is glacially slow | Project lives on `/mnt/c/...` | Move to `~/pokelab`. `setup-wsl.sh` offers to do this |

**The `/mnt/c` trap deserves emphasis.** Running from the Windows drive inside WSL
crosses a 9P filesystem bridge on every read and write — roughly 10× slower, and
SQLite writes will dominate your runtime. Keep the project in `~/pokelab`. You
can still reach it from Windows Explorer at `\\wsl$\Ubuntu\home\<you>\pokelab`.

---

## 4. Native Windows Metamon — is it really impossible?

**No, and I overstated it.** What the README actually says is that it's *written
and tested for unix* — untested, not known-broken. I told you to skip it partly
on that basis, which was more conservative than the evidence supports.

Here's what I know now, and what I don't.

**The dependency chain is:** metamon → `amago` (their RL library) → PyTorch,
gymnasium ≤ 0.29, plus a poke-env fork. PyTorch and gymnasium are fully
Windows-supported. The unknown is amago.

**Likely Windows blockers, in the order you'll hit them:**

| Blocker | Why | Workaround |
|---|---|---|
| `flash-attn` | No Windows wheels; needs Linux CUDA toolchain | Often optional — try installing without it; amago usually falls back to standard attention |
| `import fcntl` / `resource` | Unix-only stdlib modules | Fatal if in an import path — no clean fix |
| `torch.distributed` NCCL backend | NCCL is Linux-only | `gloo` works on Windows; only matters for multi-GPU *training*, which you're not doing |
| `multiprocessing` fork start method | Windows only has spawn | Sometimes fatal, sometimes fine |

**Inference-only is a much lower bar than training.** You're loading a checkpoint
and doing forward passes — none of the distributed/multi-GPU machinery is needed.
That's the strongest reason to think it might just work.

### Worth 20 minutes to find out

```powershell
cd <pokelab>
git clone --depth 1 https://github.com/UT-Austin-RPL/metamon.git external\metamon
py -3.11 -m venv external\metamon\.venv-metamon
external\metamon\.venv-metamon\Scripts\activate

pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install amago
pip install -e external\metamon
```

Then, from your PokéLab venv:

```powershell
python pokelab.py --probe-metamon
```

That reports whether metamon imports, whether amago imports, which CLI module
exists, and the exact flags it accepts. **If it imports, you're done** — set the
interpreter in Settings and skip WSL entirely.

If it dies on `fcntl` or `resource`, that's the genuine wall. Fall back to §1A.

> Use **CPU torch** (the `--index-url` above). Your 9070XT is an AMD card, and
> ROCm on Windows is a mess you don't want to enter. These models are small
> enough that CPU inference is fine — Metamon's cost is a forward pass, not a
> search, so it's milliseconds per turn either way. Your 9800X3D is a great CPU
> for this.

---

## 5. Metamon's CLI moved (relevant to you)

While checking this I found the entry point changed again:

| Version | Command | Battle-count flag |
|---|---|---|
| Paper release | `python -m metamon.rl.eval_pretrained` | `--n_challenges` |
| **Current** | `python -m metamon.rl.evaluate` | `--total_battles` |

PokéLab now **auto-detects** which one your install has. `--probe-metamon` prints
the detected module plus the real flag list. If detection ever picks wrong,
override it in `config/current.yaml`:

```yaml
engines:
  metamon:
    entry_module: metamon.rl.evaluate
    count_flag: --total_battles
    checkpoint: SyntheticRLV2
    extra_args: []          # appended verbatim to every launch
```

`extra_args` is the escape hatch — anything the probe reveals that PokéLab
doesn't set, you can add there without touching code.

---

## 6. What I'd actually do in your position

1. Run `bash setup/setup-wsl.sh` inside WSL. ~30 minutes, mostly unattended.
   You get a working humanlike-bot lab today.
2. **In parallel, if curious**, try the native Windows install in §4. Twenty
   minutes to find out. If it works, you can drop WSL.
3. Either way, use `--probe-metamon` and `--probe-network` before long runs.
   They answer empirically what documentation keeps getting wrong.

And note: **none of this blocks you from working right now.** The `scripted`
engine needs no WSL, no Rust, no Metamon. Import your team, generate a gauntlet,
run a few thousand battles today. Metamon changes opponent *quality*, not whether
the pipeline works.
