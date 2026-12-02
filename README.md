# PokeLab

Local Pokémon team testing and optimization. Run your team against a gauntlet of
meta teams in thousands of automated bot-vs-bot battles, log every game, and get
a data-backed report on what to change.

## Install (Windows)

1. Extract this zip to a real folder
2. Double-click **`Install-PokeLab.bat`**
3. Follow the wizard

Installs everything into WSL Ubuntu. No Python needed on Windows. Details in
[`docs/INSTALL.md`](docs/INSTALL.md).

**Run:** the `PokeLab` Desktop shortcut, or `PokeLab.bat`.
**Server fails with `UNC paths are not supported`?** Run `bash setup/fix-npm.sh`.
**Window invisible / `[WARN: COPY MODE]`?** Known WSL bug. Run `bash setup/fix-wslg.sh`, or use **`PokeLab-Web.bat`** (browser interface, no WSLg needed).
**Remove:** `Uninstall-PokeLab.bat`.

## Install (Linux / macOS)

```bash
bash setup/setup.sh          # add --full for foul-play + Metamon
./start-pokelab.sh
```

Docs: [`docs/INSTALL.md`](docs/INSTALL.md) (installer) ·
[`docs/SETUP.md`](docs/SETUP.md) (manual + how to run training) ·
[`docs/WINDOWS.md`](docs/WINDOWS.md) (WSL internals and native-Windows notes)

---

## What it does

- **Boots and manages** a local Pokémon Showdown server (`--no-security`, localhost only)
- **Imports** your team from a Pokepaste URL, clipboard, or file; validates against real Showdown rules
- **Builds** an opponent gauntlet from live Smogon usage stats
- **Runs** N battles per matchup, sharded, resumable, cancellable
- **Parses** every battle's protocol log: damage per mon, KO order, what killed what, switch-ins, hazard and status uptime, tera usage
- **Reports** win rates with confidence intervals, per-Pokémon contribution, losing matchups and their causes, ranked KEEP / CHANGE / TEST-NEXT
- **Optimizes** spreads, items, tera and movesets by coordinate descent with statistical racing
- **Tracks** every team version tried on a leaderboard

## Three opponent engines

| Engine | Cost/battle | Character |
|---|---|---|
| `scripted` | ~0.3 s | poke-env heuristics. Free, always available, not humanlike. |
| `metamon` | ~1–3 s | Learned from real human ladder replays. Humanlike and cheap. |
| `foulplay` | 15–40 s | MCTS search. Tactically strong, slow, plays like a computer. |

Both seats are configurable, so you can run humanlike self-play for volume and
spot-check winners against a searcher.

Only `scripted` is required. The app detects what's installed and greys out the rest.

## Honest limitations

- **No perfect game exists.** Pokémon is imperfect-information, simultaneous-move and stochastic. Every number here comes with an interval; a 5-point improvement needs ~1,570 battles per arm to detect.
- **Gens 6–8 have a mechanic gap.** No engine implements Mega Evolution, Z-Moves or Dynamax. Results there are flagged as indicative, not verdicts.
- **Battle RNG can't be pre-seeded** through the server. Seeds are recorded (auditable after the fact) but not specifiable in advance.
- **Contribution scores are associational.** Only paired ablation is causal.
- **You optimize against a bot, not the ladder.** Keep hold-out teams; if a gain doesn't replicate there, it isn't real.

## Layout

```
Install-PokeLab.bat   GUI installer (Windows -> WSL)
PokeLab.bat           launcher
pokelab.py            the app itself
installer/            wizard + uninstaller (PowerShell/WinForms)
setup/                setup scripts (setup-wsl.sh, setup.sh, setup.ps1)
config/               default.yaml, current.yaml, space.yaml
pokelab/              package: config, teams, meta, engines, runner,
                      telemetry, stats, optimize, report, server, doctor
pokelab/ui/           control hub (tkinter)
teams/mine/<fmt>/     your team versions
teams/meta/<fmt>/     opponent gauntlet
data/                 lab.sqlite, replays, worker logs, usage cache
reports/              generated .md and .html
docs/SETUP.md         step-by-step install and training setup
```

## Local only

`--no-security` servers have no authentication and no rate limiting. Everything
here points at `localhost`. No ladder play, no account automation, no public
server. Don't change that.

## Headless

```bash
python pokelab.py --cli run
python pokelab.py --cli report
python pokelab.py --doctor
```
