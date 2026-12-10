# PokéLab — Setup Guide

Step-by-step manual installation, then training setup. Every step has a verify
command. If a verify fails, stop there — later steps depend on it.

**Prefer the automatic route?** Run `setup/setup.ps1` (Windows) or `setup/setup.sh`
(Linux/macOS/WSL) and skip to §7. This guide is the manual equivalent.

---

## 0. Which parts do you need?

| Part | Required? | Gets you |
|---|---|---|
| §1–§4 core | **Yes** | Working lab with scripted agents. Enough to test teams. |
| §5 foul-play | Optional | MCTS opponent. Tactically strong, slow. Needs Rust. |
| §6 Metamon | Optional | Humanlike opponent trained on real ladder replays. Unix/WSL only. |

Start with the core. Add engines later — the app runs fine without them and
greys out what isn't installed.

---

## 1. Prerequisites

### Python 3.11 or 3.12
poke-env needs ≥3.10, foul-play needs ≥3.11. Use 3.12.

```bash
# Windows: download from python.org, TICK "Add python.exe to PATH"
# Ubuntu/WSL:
sudo apt update && sudo apt install -y python3.12 python3.12-venv python3.12-dev python3-tk build-essential
# macOS:
brew install python@3.12 python-tk
```

**Verify:** `python --version` → `3.12.x` (use `python3` on Linux/macOS)

> `python3-tk` is not optional on Linux/WSL — the control hub is a Tk app.

### Node.js 20 or 22 LTS

```bash
# Windows: installer from nodejs.org
# Linux/macOS:
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
exec $SHELL -l && nvm install 22 && nvm use 22
```

**Verify:** `node --version` → `v22.x`

### Git

**Verify:** `git --version`

---

## 2. PokéLab itself

Unzip the project somewhere sensible, then:

```bash
cd pokelab

# Windows
python -m venv .venv
.venv\Scripts\activate

# Linux / macOS / WSL
python3 -m venv .venv
source .venv/bin/activate

pip install --upgrade pip wheel
pip install -r requirements.txt
```

**Verify:** `python pokelab.py --doctor` — Python, pyyaml and poke-env show `OK`.

---

## 3. Pokémon Showdown server

```bash
mkdir -p external
git clone --depth 1 https://github.com/smogon/pokemon-showdown.git external/pokemon-showdown
cd external/pokemon-showdown
npm install
cp config/config-example.js config/config.js     # Windows: copy config\config-example.js config\config.js
```

Now enable battle logging — **this is the telemetry source, nothing works without it.**
Append to `external/pokemon-showdown/config/config.js`:

```js
exports.logchallenges = true;
```

Start it:

```bash
node pokemon-showdown start --no-security
```

Expected: `Worker 1 now listening on 0.0.0.0:8000`

`--no-security` removes auth and rate limiting. That's what makes batching
possible, and exactly why this must never be exposed beyond localhost.

**Verify:** open `http://localhost:8000` — you get a response. Leave it running,
or let PokéLab start it for you (Setup tab → Start server).

---

## 4. First smoke test

```bash
cd ../..            # back to pokelab/
python pokelab.py --cli smoke
```

Expected: `smoke test: 1 battle(s) finished`.

Two random agents played a full battle on your server. If this passes, the core
is done.

**Optional throughput check:** `python pokelab.py --cli calibrate --n 50`
Prints battles/hour at the scripted tier — your plumbing ceiling.

---

## 5. foul-play engine (optional — MCTS opponent)

Needs a Rust toolchain. On Windows also install "Desktop development with C++"
from Visual Studio Build Tools.

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
source "$HOME/.cargo/env"
```

**Verify:** `cargo --version`

```bash
git clone --depth 1 https://github.com/pmariglia/foul-play.git external/foul-play
cd external/foul-play

python3 -m venv .venv-foulplay
source .venv-foulplay/bin/activate        # Windows: .venv-foulplay\Scripts\activate
pip install -r requirements.txt
```

**Now the step everyone gets wrong.** `pip install poke-engine` builds a **generation 4**
engine by default. Skip this and your gen 9 bot makes nonsense decisions *without
any error*:

```bash
pip uninstall -y poke-engine
pip install -v --force-reinstall --no-cache-dir poke-engine \
  --config-settings="build-args=--features poke-engine/gen9 --no-default-features"
```

`--force-reinstall --no-cache-dir` is mandatory: pip cannot tell that
`--config-settings` changed and will silently reuse the gen 4 wheel. Build takes
5–20 minutes.

Swap `gen9` for `gen4`, `gen5`, etc. to target another generation. **One venv =
one generation.** Name them accordingly if you need several.

**Verify:** `python -c "import poke_engine; print('ok')"`

Then in PokéLab → Settings → *foul-play python*, set the full path:
`<pokelab>/external/foul-play/.venv-foulplay/bin/python`
(Windows: `...\.venv-foulplay\Scripts\python.exe`)

Deactivate that venv (`deactivate`) before going back to PokéLab's own.

---

## 6. Metamon engine (optional — humanlike opponent)

Metamon's README states it is written and tested for **unix and Python 3.10+**.
On Windows, install it inside WSL2 rather than fighting it natively.

```bash
git clone --depth 1 https://github.com/UT-Austin-RPL/metamon.git external/metamon
cd external/metamon

python3.10 -m venv .venv-metamon
source .venv-metamon/bin/activate
pip install -e .

mkdir -p ../../data/metamon-cache
export METAMON_CACHE_DIR="$(cd ../../data/metamon-cache && pwd)"
echo "export METAMON_CACHE_DIR=$METAMON_CACHE_DIR" >> ~/.bashrc
```

The cache holds datasets and model checkpoints — several GB. Point it somewhere
with room *before* first use.

**Verify:** with your Showdown server running, `python -m metamon.env`
(runs a few self-play battles with a progress bar).

Then Settings → *Metamon python* → `<pokelab>/external/metamon/.venv-metamon/bin/python`

### Two things to confirm on your install

Metamon's CLI moves between releases. Before a long run, check:

1. **Custom teams.** Its examples use bundled sets (`--team_set competitive`).
   Confirm how it takes your own export — check `metamon/env.py` and
   `metamon/rl/pretrained.py`. All flags live in one place
   (`pokelab/engines.py` → `MetamonSeat.argv`) so there's a single spot to fix.
2. **Which checkpoint covers your generation.** `metamon/rl/pretrained.py`
   docstrings list each model and its strong/weak generations.

> **Never mix venvs.** Metamon vendors its own fork of poke-env, incompatible
> with the mainline version PokéLab uses. Three separate venvs by design:
> PokéLab's `.venv`, foul-play's, Metamon's.

---

## 7. Generation coverage — what actually works where

Team *legality* works for all nine generations (Showdown's own validator).
Bot *mechanic support* does not:

| Gens | Mechanic | foul-play | Metamon | Verdict |
|---|---|---|---|---|
| 1–4 | none | full | strongest tier | **Best supported** |
| 5 | none | full | not covered | foul-play only |
| 6 | Mega Evolution | ✗ | ✗ | **Gap — indicative only** |
| 7 | Z-Moves | ✗ | ✗ | **Gap — indicative only** |
| 8 | Dynamax | ✗ | ✗ | **Gap — indicative only** |
| 9 | Terastallization | full | good, still improving | **Well supported** |

In gens 6–8 you can build, validate and battle legal teams, but neither bot will
use the era's signature mechanic. PokéLab shows a warning banner and stamps it on
the report rather than letting a silent gap look like a clean win rate.

---

## 8. Training setup — your first real run

Launch: `python pokelab.py` (or `Start-PokeLab.bat` / `./start-pokelab.sh`)

### 8.1 Import your team — Teams tab

Three ways: paste a **Pokepaste URL** and hit Fetch, **Paste from clipboard**
(straight from the Showdown teambuilder's Import/Export box), or **Load .txt**.

Name the version (`v1`) and click **Save as my team**. Teams are
content-addressed — the ID is a hash of the sets, so cosmetic edits don't create
a bogus new version and the leaderboard stays honest.

### 8.2 Build an opponent gauntlet

Set the count and click **From usage stats** — pulls current Smogon usage and
samples teams from real per-Pokémon distributions.

**Important caveat:** synthesized teams sample species independently, so team
*cohesion* isn't modelled — you'll get three hazard setters and no removal. Use
them for breadth screening. For verdicts, hand-add 8–12 real teams from Smogon's
sample-teams threads as `.txt` files into `teams/meta/<format>/`.

Click **Validate all**. Everything must say VALID before you run.

### 8.3 Configure the run — Run tab

| Setting | Guidance |
|---|---|
| Format | Sets which team folders are used. |
| My seat / Opponent seat | `scripted` free and fast; `metamon` humanlike; `foulplay` slow and tactical. |
| Battles per matchup | See below. |
| Workers | Start at 4; foul-play uses `workers × search_parallelism` cores. |
| Run name | Label for the leaderboard. |

The estimate panel live-updates with total battles, wall-clock estimate,
and the confidence interval you'll actually get.

**Sample sizes that matter:**

| n per matchup | ±95% CI | Detects |
|---|---|---|
| 100 | ±9.6 pp | catastrophes only |
| 400 | ±4.9 pp | ~10 pp effects |
| 1,600 | ±2.4 pp | ~5 pp effects |

Detecting a 5-point improvement needs **~1,570 battles per arm**. Anything less
and "52% → 56%" is noise. Screen cheap with `scripted`, confirm with a real engine.

### 8.4 Run

**Start run** (Ctrl+R). Progress bar shows count, battles/hour, ETA, finish
clock time, live win rate with CI, and a trend sparkline.

Stop any time (Ctrl+S) — work is sharded and checkpointed to SQLite. Relaunching
with the same settings resumes exactly where it stopped; nothing is duplicated
or double-counted.

At the end it ingests telemetry and writes a report automatically.

### 8.5 Read the report — Results tab

Double-click any leaderboard row, or pick a report and **Open in browser**.

You get win rate + Wilson CI per matchup, per-Pokémon contribution scores, a
"what is killing you" table (which of your mons died to which move), and ranked
**KEEP / CHANGE / TEST-NEXT** recommendations with the evidence behind each.

> Contribution scores are **associational**. "We win 78% when Gholdengo survives"
> mostly means surviving is downstream of already winning. The only causal test is
> ablation: swap the mon, re-run the same gauntlet, compare.

### 8.6 Optimize (do this last)

Copy `config/space.example.yaml` → `config/space.yaml` and define a shortlist of
spreads/items/tera/movesets per Pokémon.

Why a shortlist: the raw space — EVs × natures × items × moves × tera across six
Pokémon — is roughly **10⁹⁰**. Unsearchable. You curate candidates worth testing;
the optimizer decides between them statistically.

Hit **Estimate cost** first. Then **Start optimizing**: coordinate descent with
successive-halving races, typically 5–20× cheaper than testing every candidate
at full sample size. A change is only accepted when its CI clears the incumbent's.

**Overfitting is the real risk.** You are optimizing against *this bot* on *this
gauntlet*. Keep hold-out teams (`teams.holdout` in config) that are never
optimized against — if a gain doesn't replicate there, it isn't real.

---

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `tkinter is missing` | `sudo apt install python3-tk`. Or run headless: `python pokelab.py --cli run` |
| `EADDRINUSE :8000` | Stale server. `pkill -f pokemon-showdown`, or let PokéLab auto-pick a free port. |
| Bot plays gen9 like it's 2007 | You have the **gen 4** poke-engine. Rebuild with `--force-reinstall --no-cache-dir` (§5). |
| `error: can't find Rust compiler` | `source $HOME/.cargo/env`. Windows: install MSVC C++ build tools. |
| `linker 'cc' not found` | `apt install build-essential` / `xcode-select --install` |
| Team validation rejects synthetic teams | Expected — item/move name mapping is imperfect. Invalid teams are flagged, not silently used. |
| `poke_env` behaves differently between scripts | Wrong venv active. Check `which python`. Never cross-install between the three venvs. |
| Both workers idle, no battle starts | One seat must challenge, the other accept. Check `data/worker_logs/` — whichever never logged "waiting" needs its mode flipped. |
| Metamon checkpoint download fills disk | Set `METAMON_CACHE_DIR` to a roomy path *before* first use. |
| Win rate changed and nothing changed | Machine load changes foul-play strength (search time is wall-clock). Or n is too small (§8.3). |
| WSL2 can't reach a Windows-native server | `curl http://localhost:8000` from WSL2. If it fails, run the server inside WSL2 too. |
| Everything looks broken | Setup tab → **Diagnostics** copies a full environment report to your clipboard. |

---

## 10. Reproducibility — what you actually get

| Thing | Reproducible? |
|---|---|
| Which matchups ran, with which exact teams | Yes — content hashes + run manifest |
| Config, code version, engine settings | Yes — stored per run |
| Optimizer's candidate proposals | Yes — seeded RNG |
| **The battle RNG itself** | **No** — the server chooses it |

Seeds *are* recorded in the server's battle logs, so any past battle is auditable
after the fact. They just can't be set in advance through the challenge flow.
Pre-seeded battles would mean driving the simulator directly, which rules out
both websocket-based engines.

---

## Command reference

```bash
python pokelab.py                    # control hub (normal use)
python pokelab.py --doctor           # environment check
python pokelab.py --cli smoke        # verify server + poke-env
python pokelab.py --cli calibrate    # measure battles/hour
python pokelab.py --cli teams        # validate all teams
python pokelab.py --cli metateams --n 20
python pokelab.py --cli run          # headless batch
python pokelab.py --cli report
python pokelab.py --cli leaderboard
```

**Shortcuts:** Ctrl+R run · Ctrl+S stop · F5 re-check environment · Ctrl+L clear log · Ctrl+Q quit
