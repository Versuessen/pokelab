# PokeLab

Local Pokémon team testing and optimization. Run your team against a gauntlet of
meta teams in thousands of automated bot-vs-bot battles, log every game, and get
a data-backed report on what to change.

## Install the desktop app (recommended)

Download the installer for your system from the
[latest release](https://github.com/Versuessen/pokelab/releases/latest):

| System | File |
|---|---|
| Windows 10/11 | `PokeLab_<version>_x64-setup.exe` |
| Fedora / openSUSE | `PokeLab-<version>-1.x86_64.rpm` |
| Ubuntu / Debian | `PokeLab_<version>_amd64.deb` |
| Any Linux | `PokeLab_<version>_amd64.AppImage` |

On first start PokeLab sets itself up: its own Python, the Pokémon Showdown
battle simulator, the damage calculator and the Pokémon icons (a few minutes,
once, with nothing to choose). After that everything runs on your computer, and
the app updates itself when a new release is published.

### Using it

1. **Train → pick a format.** Every Showdown format is there, kept up to date
   automatically; the current Pokémon Champions regulation is marked.
2. **Pick a team:** start empty, from a team in the **Library** (what people
   actually play, from public replays), from **My teams**, or build it right in
   the app. Lock 🔒 the Pokémon you want to keep.
3. **Start.** PokeLab plays thousands of battles against the current meta,
   changes one thing at a time (Pokémon, moves, item, ability, nature,
   EVs/Stat Points, IVs, Tera), keeps only what wins more, tries other routes
   when it gets stuck, and stops by itself. The result is the best team it found,
   measured on opponents it never trained against, plus a game plan for playing it.

Singles and doubles formats can be trained (VGC and Champions VGC included).
Under **Training settings** you can change what counts as a good result and how
the training searches, and continue a finished training with new settings. Optional extra
engines (foul-play, Metamon) are in **Settings → Show expert tools →
Components** on Linux; on Windows they need the WSL install below. Details:
[`docs/INSTALL.md`](docs/INSTALL.md). Reading the results:
[`docs/how-to-read-the-numbers.md`](docs/how-to-read-the-numbers.md) (also under
**Reading the numbers** in the app).

## Install from source (command line)

**Windows, full engines through WSL:** extract the zip to a real folder,
double-click **`Install-PokeLab.bat`** and follow the wizard. Everything goes
into WSL Ubuntu; no Python is needed on Windows. Run it with the `PokeLab`
Desktop shortcut or `PokeLab.bat`; remove it with `Uninstall-PokeLab.bat`.
If the server fails with `UNC paths are not supported`, run
`bash setup/fix-npm.sh`. If the window is invisible or shows
`[WARN: COPY MODE]` (a known WSL bug), run `bash setup/fix-wslg.sh` or use
**`PokeLab-Web.bat`**.

**Linux / macOS:**

```bash
bash setup/setup.sh          # add --full for foul-play + Metamon (Fedora, Debian/Ubuntu, Arch, openSUSE)
./start-pokelab.sh
```

The command line has everything the app has: `python pokelab.py --help`.
`python pokelab.py components` shows and installs the same components the app
installs on first start, and `python pokelab.py auto --spec spec.json` runs the
app's one-button training (see `pokelab/autotrain.py` for the spec).

Docs: [`docs/INSTALL.md`](docs/INSTALL.md) (installers) ·
[`docs/SETUP.md`](docs/SETUP.md) (manual + how to run training) ·
[`docs/WINDOWS.md`](docs/WINDOWS.md) (WSL internals and native-Windows notes) ·
[`docs/releasing.md`](docs/releasing.md) (how releases are built)

---

## What it does

- **Boots and manages** a local Pokémon Showdown server (`--no-security`, localhost only)
- **Imports** your team from a Pokepaste URL, clipboard, or file; validates against real Showdown rules
- **Builds** an opponent gauntlet from live Smogon usage stats
- **Runs** N battles per matchup, sharded, resumable, cancellable
- **Parses** every battle's protocol log: damage per mon, KO order, what killed what, switch-ins, hazard and status uptime, tera usage
- **Reports** win rates with confidence intervals, per-Pokémon contribution, losing matchups and their causes, ranked KEEP / CHANGE / TEST-NEXT
- **Optimizes** your team: spreads, items, Tera, moves and (at most 2) species swaps, worst-performing slot first, each change accepted only by a paired SPRT on fresh battles
- **Generates** teams under your constraints (`--mode build`) or explores off-meta ones (`--mode novel`): several distinct legal teams, each with a CI from fresh battles
- **Tracks** every team version tried on a leaderboard

## Engines

| Engine | Character |
|---|---|
| `scripted` | poke-env heuristic plus PokeLab's gimmick patch, in-process. Always available, not humanlike. Uses Tera, Mega, Z-moves and Dynamax (measured 6/6, 4/4, 4/4, 4/4 in `probe-caps`). |
| `subproc` | The same heuristic in its own process: uses more CPU cores. |
| `metamon` | Policies trained on human ladder replays plus self-play (UT Austin). The humanlike seat. Own Python 3.11 venv; CPU works. |
| `foulplay` | MCTS search. Tactically strong, slow, plays like a computer. Needs a poke-engine build matching the format. |

Any combination works on either seat. Speed and memory depend on your machine:
run `python pokelab.py calibrate --engine <name>` once per engine, and every
estimate uses your numbers. `python pokelab.py probe-caps --engine <name>`
checks whether an engine actually uses Tera/Mega/Z/Dynamax in your format.

Only `scripted` is required. The app detects what's installed and greys out the rest.

## Honest limitations

- **No perfect game exists.** Pokémon is imperfect-information, simultaneous-move and stochastic. Every number here comes with an interval; a 5-point improvement needs ~1,570 battles per arm to detect.
- **Mechanic support differs per engine and is probed, not assumed.** A run warns when an engine was never seen using a mechanic its format has; those results are indicative only.
- **Battle RNG can't be pre-seeded** through the websocket server. Seeds are recorded per battle (auditable after the fact). Showdown's stdin simulator does accept a seed; using it for paired comparisons is planned.
- **Contribution scores are associational.** Only paired ablation is causal.
- **You optimize against a bot, not the ladder.** Keep hold-out teams; if a gain doesn't replicate there, it isn't real.

## Humanized evaluation

A team that only wins when a perfect searcher pilots it is no use to a human, so
finalists are measured twice against the same opponents:

- **humanlike**: my seat played by `metamon:Abra` (about 50 % GXE against humans, a
  median ladder player, sampling its moves); this is the number to choose by
- **ceiling**: my seat played by `metamon:Kakuna` (about 71 % GXE), the strongest local model
- **gap** = ceiling − humanlike, paired draw by draw. A small gap means the team is
  **forgiving**.

Opponents come from a named, versioned **pool**, a weighted mix of policies that
stands in for a rating band (`config/pools/ladder-1500.yaml`, `ladder-1800`,
`stress-test`). The weights are a model, not a measurement, and every report
prints them. Opponent teams come from the hold-out split, which the search never saw.

Seats can be any policy string: `scripted`, `foulplay`, `metamon:Abra`,
`metamon:Kakuna@temperature=0.8`. Change them in `config/*.yaml` under
`evaluation:` or per run (`--pool ladder-1800 --humanlike metamon:SmallRLGen9Beta`).
With Metamon on both seats, each battle needs about 3.5 GB of RAM, and PokeLab runs
only as many parallel workers as fit in free memory.

## Game plan

`pokelab plan` turns your team's logged battles into a study document:

- **Identity:** archetype, win conditions, who to preserve and who is fine to trade early
- **Team preview table:** the best lead against each common threat and archetype, with n and
  a CI. A ✓ means it beats the other leads after false-discovery control.
- **Threat cheat sheet:** your answers in order, with @smogon/calc numbers, speed tiers and
  how often each answer actually KO'd the threat in your battles
- **Decision rules:** mined from the logs (leads, Tera timing and target, who to keep alive,
  who must not fall first). Only rules that survive Benjamini–Hochberg correction are shown,
  each with both sides' n, a 95 % CI and q. "Keep X alive" rules compare games with the same
  number of mons left, so they mean "X specifically matters", not just "you were winning".

`plan --vs "six species"` answers in well under a second: lead, their likely sets,
your answers and the relevant rules. `review <replay>` checks a **finished** game of
yours against the plan and lists the turns where the strongest local engine disagreed
most. Both are offline study tools: live battles are refused, and nothing ever connects
to a game in progress.

## Constraints (team generation)

```yaml
format: gen9ou
must_include: [Pelipper, Barraskewda]
banned: [Kingambit]
archetype: rain
roles: {hazard_setter: ">=1", hazard_removal: ">=1", speed_control: ">=1", pivot: ">=2"}
max_low_usage: {threshold: 0.05, count: 2}    # at most 2 mons under 5% usage
tera: {allowed: any}                          # any | none | [Water, Steel]
lock: {Pelipper: {item: Damp Rock}}           # never touched by the search
```

Generation is a quality-diversity search. Damage calcs and usage cohesion pre-filter
the candidates for free, cheap battles rank them, and promising ones get more battles.
The reported win rates come only from a final round of fresh battles. `status` also shows how well
the cheap stages agreed with the expensive ones (Spearman ρ with a CI), so you can
see whether to trust them.

## Layout

```
Install-PokeLab.bat   GUI installer (Windows -> WSL)
PokeLab.bat           launcher
pokelab.py            the lab engine (CLI; the desktop app runs `pokelab.py api`)
desktop/              the desktop app: Tauri shell (src-tauri/) + React UI (src/)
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

The desktop app follows the same rule. Its lab engine listens on 127.0.0.1 only,
on a random port, and every request must carry a token that is new for each
launch. The window reaches it only through the app shell, never over the
network. The only downloads are the components you install from Setup (Python,
Node.js, Showdown, the damage calculator, optional engines), app updates, Smogon usage
stats, and finished replays you ask it to review.

## Headless

```bash
python pokelab.py run            # batch from config
python pokelab.py report
python pokelab.py calibrate --engine metamon --workers 1
python pokelab.py probe-caps --engine foulplay
python pokelab.py probe-metamon
python pokelab.py build-field    # weighted opponent field: sample teams + cohesive synthetic, hold-out split
python pokelab.py candidates --species "Great Tusk"
python pokelab.py train --mode optimize --budget 2h   # resumable; Ctrl-C pauses
python pokelab.py resume <session> --budget 1h
python pokelab.py status <session>
python pokelab.py train --mode build --constraints config/constraints/rain_example.yaml --budget 1h
python pokelab.py train --mode novel --budget 2h      # off-meta search, reports ladder-expectedness
python pokelab.py export <session> --key <team> --out team.txt
python pokelab.py check-team --team team.txt --constraints config/constraints/rain_example.yaml
python pokelab.py confirm <session>                   # champion vs original on the hold-out set
python pokelab.py humanize <session> --budget 3h      # humanlike vs ceiling pilot, per finalist
python pokelab.py report <humanize-session>           # Markdown + HTML report
python pokelab.py pools                               # opponent pools, members and weights
python pokelab.py plan                                # game plan + one-page cheat sheet for your team
python pokelab.py plan --vs "Great Tusk, Gholdengo, Kingambit, Dragapult, Iron Valiant, Zamazenta"
python pokelab.py plan collect --budget 2h            # more battles with the humanlike pilot for the plan
python pokelab.py review https://replay.pokemonshowdown.com/gen9ou-1234567890
python pokelab.py ablate --n 10                       # causal value of each slot
python pokelab.py sprt-sim                            # what your acceptance test costs
python pokelab.py --doctor
```
