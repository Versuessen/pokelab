# Install PokéLab

There are two ways to install PokéLab. Both run everything on your own computer.

| | Desktop app | Command line (WSL on Windows) |
|---|---|---|
| Get it | an installer from [Releases](https://github.com/Versuessen/pokelab/releases/latest) | this repository or its zip |
| Updates | automatic, on start | `git pull` / new zip |
| Showdown, damage calc, icons | installed automatically on first start | `setup.sh` / the wizard |
| foul-play, Metamon | expert Components page on Linux; WSL route on Windows | `setup.sh --full` / the wizard |
| Interface | the app | `pokelab.py` commands, the Tk hub or the web UI |

## Desktop app

1. Download the installer for your system from the latest release:
   - **Windows 10/11:** `PokeLab_<version>_x64-setup.exe`. It installs for your
     user only, without admin rights. If Windows SmartScreen warns about an
     unknown publisher (the app isn't code-signed), choose *More info → Run anyway*.
   - **Fedora / openSUSE:** `PokeLab-<version>-1.x86_64.rpm` (`sudo dnf install ./PokeLab-*.rpm`).
   - **Ubuntu / Debian:** `PokeLab_<version>_amd64.deb` (`sudo apt install ./PokeLab_*.deb`).
   - **Any other Linux:** `PokeLab_<version>_amd64.AppImage` (`chmod +x`, then run it).
2. Start PokéLab. The first start sets everything up by itself and shows its
   progress: a private Python 3.12 for the lab engine (about a minute), then the
   Pokémon Showdown battle simulator (a few minutes), the damage calculator and
   the Pokémon icons. Node.js is used from your system when it is version 20 or
   newer; otherwise a portable copy is downloaded and checked against its
   published SHA-256. There is nothing to choose.
3. Showdown stays up to date on its own: PokéLab checks for a newer version in
   the background and switches to it at the next start, before any battle runs,
   so new formats and regulations appear without an app update. Every result
   records the exact Showdown version it was played with.
4. Optional, Linux: **foul-play** (5–20 minutes; it compiles a Rust engine and
   installs Rust for your user if needed) and **Metamon** (about 3 GB with
   models), under Settings → Show expert tools → Components. On Windows these
   engines need the command-line WSL install below; the Windows app runs
   everything else natively.

### Where things are

Everything the app creates lives in one folder:

- **Linux:** `~/.local/share/PokeLab`
- **Windows:** `%LOCALAPPDATA%\PokeLab`

It holds the lab engine, its Python (`runtime/`, `.venv/`), the installed
components (`external/`), your teams, settings (`config/current.yaml`), battle
data (`data/`) and reports (`reports/`). App updates replace only the program
files and keep everything else. Uninstalling the app leaves this folder, so
reinstalling keeps your data. Delete the folder to remove it all.

The same folder works with the command line:
`~/.local/share/PokeLab/.venv/bin/python ~/.local/share/PokeLab/pokelab.py status`.

### If the first start fails

The window shows what failed and a **Try again** button (Show details has the
log). The usual cause is no internet on first start: Python, Showdown and the
icons are downloaded once. Icons are optional: without them PokéLab shows names.

## Command line

### The short version (Windows → WSL)

1. Extract the zip to a real folder (e.g. `C:\PokeLab`) — **not** inside the zip viewer
2. Double-click **`Install-PokeLab.bat`**
3. Follow the wizard

That's it. The wizard checks WSL, installs everything into Ubuntu, and puts a
shortcut on your Desktop.

---

## What the wizard does

| Step | What happens |
|---|---|
| **Welcome** | Explains what gets installed and where |
| **System check** | Verifies Windows version, WSL, Ubuntu, and free disk space. If WSL or Ubuntu is missing, a button installs them |
| **Components** | Pick your bots. Core is required; Metamon and foul-play are optional |
| **Installing** | Live progress bar and log. 10–45 minutes depending on choices |
| **Finished** | Desktop shortcut + launch |

Everything installs **inside WSL Ubuntu**. Windows stays your main OS; nothing
outside WSL is modified except the shortcut.

---

## Time and space

| Selection | Download | Time |
|---|---|---|
| Core only | ~600 MB | ~10 min |
| Core + Metamon | ~4 GB | ~25 min |
| Core + Metamon + foul-play | ~5 GB | ~45 min |

foul-play is slow because it compiles a Rust engine. Metamon is large because of
PyTorch. Both can be added later by re-running the installer — completed steps
are skipped.

---

## If WSL isn't installed yet

The wizard detects this and offers a button. It runs `wsl --install -d Ubuntu`
in an elevated window. Then:

1. **Restart Windows** (required — the wizard will tell you)
2. Open **Ubuntu** from the Start Menu once. It asks for a username and password.
   This password is your WSL `sudo` password — remember it, the installer needs it
3. Run `Install-PokeLab.bat` again

> The username/password you pick here is local to Ubuntu. It has nothing to do
> with your Windows or Microsoft account.

---

## During installation

**If the log seems to pause early on**, `sudo` is probably waiting for your WSL
password. A console window may be behind the installer — check the taskbar. The
installer prints a note about this before it starts.

The npm and PyTorch steps are genuinely slow and produce little output for
minutes at a time. The progress bar keeps moving between stages, not during them.

You can cancel safely. Re-running resumes rather than restarting.

---

## After installing

**Launch:** the `PokéLab` Desktop shortcut, or `PokeLab.bat` in the install folder.

The window appears on your Windows desktop like a normal program — that's WSLg
forwarding the GUI out of WSL. First launch takes a few seconds longer.

**First run, three steps:**

1. **Teams tab** → paste your Pokepaste URL → Fetch → Save as my team
2. **Teams tab** → set a count → From usage stats → Validate all
3. **Run tab** → Start

Then read `docs/SETUP.md` §8 for what the numbers mean and how to size your runs.

---

## Where things live

| What | Path |
|---|---|
| Install (inside WSL) | `~/pokelab` |
| From Windows Explorer | `\\wsl$\Ubuntu\home\<you>\pokelab` |
| Teams | `~/pokelab/teams/` |
| Reports | `~/pokelab/reports/` |
| Database | `~/pokelab/data/lab.sqlite` |

You can open the WSL path in Explorer and drag team files in and out normally.

> Keep the install on the Linux filesystem. Moving it to `C:\` makes SQLite
> writes roughly 10× slower.

---

## Command line, if you prefer

```bash
wsl -d Ubuntu
cd /mnt/c/PokeLab              # wherever you extracted it
bash setup/setup-wsl.sh --yes --engines core,metamon --target ~/pokelab
```

Engine options: `core`, `metamon`, `foulplay` (comma-separated).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| "Could not find installer\PokeLab-Installer.ps1" | You ran it from inside the zip viewer. Extract to a real folder first |
| Wizard opens then closes instantly | Run `powershell -ExecutionPolicy Bypass -File installer\PokeLab-Installer.ps1` in a console to see the error |
| "Ubuntu responds: MISSING" | Open Ubuntu from the Start Menu once to finish first-run setup, then Re-check |
| Window says "Not Responding" | Fixed in this build. The installer now polls output on a timer and shows an elapsed-time heartbeat, so long silent stages (npm, PyTorch) no longer freeze the UI |
| "sudo rejected the password" with a correct password | Fixed in this build (an escaping bug corrupted the newline, so no password could ever work). If it recurs, verify with `wsl -d Ubuntu` then `sudo -v` |
| Asks for a password | That is your **Ubuntu/WSL** password (set on Ubuntu first run), not your Windows password. Forgot it? `wsl -d Ubuntu -u root passwd <yourname>` |
| Fails partway | Save log to Desktop on the failure page, then re-run — it resumes |
| "There is no distribution with the supplied name" | Fixed in this build. If it recurs, the install path or distro name likely contains a space — the installer now checks for both. Fall back to the command-line install below |
| Server log shows `UNC paths are not supported` / `C:\\WINDOWS\\system32\\cmd.exe` | Windows npm was used inside WSL and corrupted `node_modules`. Fix: `bash setup/fix-npm.sh` |
| Server "starting" then idles, nothing happens | Node installed via nvm is invisible to non-interactive shells. Run `bash setup/fix-node-path.sh` inside WSL, or set `server.node_bin` in `config/current.yaml`. The app now auto-discovers it |
| Shortcut does nothing | Run `PokeLab.bat` from a console to see the error. Usually `~/pokelab` moved |
| Window opens but is INVISIBLE, title shows `[WARN: COPY MODE]` | **Known WSL bug** ([microsoft/WSL#40618](https://github.com/microsoft/WSL/issues/40618), WSL 2.7.3) — `/mnt/shared_memory` is not mounted so WSLg cannot render. Fix once: `bash setup/fix-wslg.sh`. Or skip WSLg entirely: `PokeLab-Web.bat` |
| GUI won't display | Needs WSLg (Windows 11, or Windows 10 with recent updates). Check with `wsl --version`. Fallback: `python pokelab.py --cli run` |

To remove everything: **`Uninstall-PokeLab.bat`** (offers to back up teams and
reports first). It leaves WSL and Ubuntu alone.

---

## What's deliberately not automated

The installer won't enable virtualization in your BIOS, and it won't install WSL
without asking — that needs elevation and a restart. Everything after that is
hands-off apart from your sudo password.
