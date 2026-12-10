# Changelog

## v2.5.0

Design notes: `docs/DECISIONS.md` D67–D73.

### Fixed
- **Pause took minutes on Windows.** Tasks run without a console window, so the Ctrl+Break the backend sent never arrived; the training ran on until a hard kill after 90 s and then looked "running" until marked stale (300 s). Pause, resume and stop now go through control files (`pokelab/control.py`, `POKELAB_CONTROL`), polled 4× a second. The hard stop kills the whole process tree (`taskkill /T`) after 30 s.
- **Trainings outlived the window.** The app kills its backend on exit, and task processes (own process groups) kept battling unseen. Tasks now watch the backend's PID (`POKELAB_PARENT_PID`) and save and stop when it is gone.
- **Discord showed "Using PokeLab" on a training** while its data loaded (no fallback text for the training screen, and no hint until the first response). The last status of each training is reused at once.
- **Blank moment when opening a training** (a lazy chunk plus a spinner in a squashed container): the training screen is bundled, other screens preload while idle, and a skeleton of the page shows while data loads. Start opens the training page immediately.
- `web.py` (legacy WSL browser UI) bound 0.0.0.0; now 127.0.0.1.

### Added
- **Warm pause**: `Session.pause()` cancels in-flight battles and waits with everything loaded (`_wait_paused`); `resume()` continues in ~1 s (measured 0.8 s to paused, 0.2 s to running, first battle after 2.8 s). Idle for 30 min (`pause_idle_s`) the process ends; resume then starts cold as before. Task states: queued, running, pausing, paused, resuming, stopping.
- **Queue**: `auto`/`resume` tasks wait while another training battles (`API.busy_training`, `run_queue`); a paused training does not block the queue.
- **Cores for battles**: `data/app/settings.json` `reserve_cores` (default 1, or 2 above 8 cores) → `POKELAB_CORES` → `batch.workers`.
- **Training overview rework**: tabs Overview / How it decides / Timeline / Console; `training_view.search` (screening: per-version battles, wins, P(best), P(beats current), thresholds, budget; head-to-head: pairs, discordant counts, LLR, bounds, α, β, δ, max pairs) and `phase_plan`; collapsible settings, bring plan and bot behaviour.
- **Team names with evidence** (`appapi._evidence`): brought share, impact (KOs + damage) and Mega forms per base species from the team's own battles (≥ 40 battles); with several Mega Stones the bonus goes to the one that Mega Evolved most; `minSpeed` facts for Trick Room sweepers; `archetype()` labels.
- **Export** (`components/Export.jsx`): Showdown text, PokéPaste upload (`/api/export/pokepaste`, the only time a team leaves the PC, on a button press), team picture (canvas PNG, clipboard + `exports/`), printable entry guide (Stat Points in Champions: Showdown's Champions mod stores them as EVs), game plan "Save as PDF or print".
- **Notifications** (`tauri-plugin-notification`, `components/Notifier.jsx`), **close guard** (`components/CloseGuard.jsx`), **automatic updates** (installed while nothing battles; Windows; needs the signing secrets), update check every 6 h.
- **Self-check** (`pokelab selfcheck`, Settings): doctor checks, writable folders, database integrity (`PRAGMA quick_check`), icons, and a test battle. **Support file** (`/api/support-file`): logs, settings, diagnostics, recent task output, training list; no teams or battle data.
- **Second-PC helper** (`pokelab/helper.py`): helper server on port 8770 only while switched on; private-network clients only; HMAC-SHA256 signatures keyed by an 8-character pairing code over method, path, time, nonce and body; ±120 s clock window, replay cache, 10 bad signatures → 10 min block. Jobs play on the helper's simulator and return its battle logs, recorded here by `BatchRunner.record_remote` through the same parser (`battlelog.from_dict`). Helpers must run the same simulator commit. Helper slots are used first; a failed remote job is played locally; pause abandons remote jobs at once.

## v2.5.0 (part 1): Discord status

Design notes: `docs/DECISIONS.md` D67.

### Added
- **Team names** (`pokelab/teamname.py`, `POST /api/team-name`): `<key Pokémon> <signature> <role>`, e.g. "Incineroar Fake Out Pivot", "Mega Kangaskhan Parental Bond Sweeper", "Amoonguss Rage Powder Redirector". Facts come from the simulator (`teams_tool` op `namefacts`): the forme a set battles as (Mega Stone → Mega forme and ability), types, base stats, every move's category/power/target/priority/effects, how many species learn each move and hold each ability. Roles (Redirector, Setter, Trapper, Sweeper, Pivot, Wallbreaker, Scarfer, Spreader, Speed Control, Support, Wall, Attacker) are scored per Pokémon and adjusted by the team (slow teammates for Trick Room, weather abusers for setters, sweepers for redirectors); the key Pokémon is the best score plus a Mega bonus and raw offence. Signature: a move ≤ 3 species learn, a move working with its own ability or the team's weather/terrain, a defining ability, or the role's own move. Cached by set.
- **Meta names**: the library's most played 300 teams per format are named in the background (`team_names` table); `/api/library` returns them. A team sharing 5 of 6 Pokémon with named meta teams uses their key Pokémon unless its own pick scores 2.5+ higher; role and signature always come from the team's own set.
- **Discord status** (`desktop/src-tauri/src/presence.rs`, `desktop/src/lib/discord.js`): local IPC via `discord-rich-presence`; latest wish wins, at most one update per 4 s, reconnect every 20 s while Discord is closed, application ID 1580318701217910796 built in (override with `POKELAB_DISCORD_APP_ID`). Screens publish hints (`useDiscord`, a stack so dialogs cover their screen). During a training the second line rotates every 15 s; `training_view.presence` adds the slot being tuned, the weakest opponent group (weather word, Trick Room or key Pokémon, ≥ 20 battles, < 50%) and the MVP (KOs + damage dealt, ≥ 30 battles), refreshed every 25 battles. Settings: on by default; "Only the format" hides team name, artwork, tuned Pokémon, weakest matchup and MVP. Art assets in `desktop/discord-assets/`.

## v2.4.0: bots, meta overview, more sources (2026-12-09)

Design notes: `docs/DECISIONS.md` D63–D66.

### Added
- **Smart bots** (`engine_shims/smart.py`): one-turn lookahead for singles on top of the heuristic bot (speed order incl. Trick Room, Tailwind, paralysis, Scarf and priority; knock-outs before the reply; damage taken; switch-ins). Policy option `brain=fast|smart|mix` (`--brain` for subprocess seats), set for both seats by `apply_bots` from the spec's `bots`. Benchmark vs fast, same teams both sides: 57.3% of 480 games (Champions BSS Reg M-D), 0.03 s per battle. A doubles lookahead layer was tried in five variants (45–50%) and dropped; doubles always use the fast pair search.
- **Behaviour check** (`pokelab/behaviour.py`, `GET /api/trainings/<id>/behaviour`): switches per turn, Protect share, non-damaging move share, Mega/Tera share and turn, game length, for the training's battles and 40 recent public replays (cached a week), plus a similarity score.
- **Meta overview** (`library.meta_overview`, `GET /api/meta?format&days`): usage share, win rate, 7-day trend, rising, sets per Pokémon from revealed items/abilities/moves/Tera (Tera hidden where the format has none), cores by lift ≥ 1.1.
- **VGCPastes** (`library.store_pastes`): tabs found in the sheet's HTML view, matched by regulation tag (Champions tabs only for Champions formats), CSV rows with PokéPaste links imported as full teams (source `paste`, 60 per run, refreshed every 12 h).
- **Best-of-3 matches**: replays without `|rated|` and with "Best of = 3/5" are tagged (`replays.match`, library schema v2, team source `+match`); their appearances count twice in a training's opponent weights.
- **Smogon blend** (`usage.blend`): per-species mixture of Smogon chaos stats and the library, Smogon weight 0.6 for last month falling to 0.2 with age; cutoff default 1630. Opponent weights × √(relative Smogon usage), clipped to 0.5–2.

## v2.3.0: what to bring, regulation watch (2026-12-09)

Design notes: `docs/DECISIONS.md` D61–D62.

### Added
- **Bring N of 6.** Formats with `pickedTeamSize` below the team size get a `bring` phase between the search and the final measurement (`AutoMode._bring`). For the `bring_opponents` (6) most common training opponents: the bot's own choice plus the `bring_arms` (5) best choices by a type-matchup pre-score (`pokelab/bring.py`), `bring_k1` (12) battles each; the bot's choice and the two best go to a second round of `bring_k2` (24). A choice is adopted when a one-sided two-proportion test against the bot's own choice gives p < `bring_p` (0.2). The order reaches the bot as an engine policy option (`scripted@preview=341256`, `--preview` for subprocess seats; `_forced_order` in the heuristic player), so it is stored with every job and battle. The final measurement plays the champion with the adopted choice of the most similar training opponent (at least all but two Pokémon shared). The bot's own picks are read from the simulator's input logs so every opponent gets a concrete recommendation.
- `training_view` returns `bring` (plan, pick, leads); the result card says how many hold-out teams used a plan.
- **Regulation watch** (`pokelab/legality.py`): validates My teams and every training's best team; cached by format+team hash and Showdown commit in `data/app/legality.json`, re-checked after a Showdown update or every 6 hours. Unfinished saved teams are not flagged. `GET /api/legality`, `POST /api/legality/check|repair|dismiss`. Repair drops Pokémon not allowed any more, re-completes illegal sets (`Knowledge.repair`), fills the team back up (`fill_team`) and saves a new My team.
- UI: `LegalityProvider`, notice on Train, Not legal chips in My teams and Your trainings, repair dialog with Train this team; What to bring card (table / cards).

## v2.2.x: bug-fix pass (2026-12-09)

Design notes: `docs/DECISIONS.md` D59–D60.

### Fixed
- **Blank screens.** Every screen is wrapped in an error boundary (plus one around the whole window); lazy screen chunks retry once. Errors are shown with details and written to `data/logs/ui-errors.log` via `POST /api/client-error`. The training view tolerates missing fields (no best team yet, no progress, sessions from older versions).
- **Icons.** Served as base64 by `GET /api/icon-sheet/<name>` and shown from `blob:` URLs; the Tauri asset protocol (and its scope with Windows paths) is gone. Downloads are all-or-nothing (`.part` + replace, PNG end check), fall back to certifi on certificate errors, are retried in the background (`ensure_icons_async`) and report their error in `/api/iconmap`. Settings shows the status with Try again (`POST /api/icons/retry`).
- **First crawl of a format** stopped only when it reached known replays (up to 20 pages); it now stops at the target (150 for a training). Crawls touch a heartbeat; a training waits for a crawl already running in the app instead of starting a second one, and the library does the same. Progress lines `[library] read N of M replays` feed the Preparing card.
- **Trainings crashed** when a usage swap proposed a battle-only forme from replays ("Metagross-Mega is not legal"). `Knowledge.team_forme` maps it to the team species plus its Mega Stone / orb; neighbour generation is guarded per kind of change and per candidate, so one bad candidate is skipped and logged.
- **Session status**: a `running` session whose task ended in this app is shown as interrupted at once; one not owned by this app after 5 minutes without an update (was 15). The training page shows the error of a failed task.
- **Draft updates** in Train used a stale copy when two fields changed in one click (paste, Clear, remove slot); now functional updates. Saved drafts from older versions are normalised.
- **Dialogs**: Escape works without focus inside, visible close button, Tab stays inside.
- **Library**: source labels (replay / tournament / sample), Tournament teams tab, Refresh reloads, one-time clean-up of old tournament names (`PRAGMA user_version` 1).
- **Store**: no state updates when backend info or tasks did not change; finished tasks are polled once.
- **Windows**: backend and task processes run with `PYTHONUTF8=1`.
- Format search matches word starts and keeps Showdown's section order; team editors cap at six slots; My teams delete confirms, save errors are shown; Settings layout and hint font.

## v2.2: doubles, training settings, tournament teams (2026-12-04)

Design notes: `docs/DECISIONS.md` D55–D58.

- Game plan: doubles leads are reported as pairs; cached plan features are re-parsed once (features v2).

### Added
- **Doubles** for every Showdown doubles format (VGC, Champions VGC Reg M-D, 2v2 Doubles, …). Triples, multi battles and free-for-all stay unsupported (labelled in the format list).
  - **Doubles brain** (`engine_shims/doubles.py`). It scores every legal action of both slots (poke-env's `valid_orders`, so targets and Mega/Tera/Dynamax variants are exact) and picks the best pair:
    - **damage:** a damage estimate with real stats for its own side, STAB/Tera, the type chart, immunity abilities, spread 0.75×, weather, burn, items and accuracy;
    - **focus fire:** damage on the same foe adds up before capping, and a knock-out bonus scales with the foe's threat;
    - **partner damage:** spread moves count the damage to the partner (unless it protects);
    - **support:** Protect when threatened (not twice in a row), Fake Out only on the first turn and not into Ghosts or Inner Focus, Tailwind and Trick Room by the speed balance, Helping Hand as 1.5× the partner's damage, redirection for a threatened partner, setup when safe, sleep and status where it sticks (sleep clause respected), and switching only out of clear danger;
    - **gimmicks:** at most one Mega/Tera/Dynamax per turn.

    Both the in-process and the multi-process bots use it.
  - **Team preview in doubles:** lead with Fake Out, Tailwind, Trick Room and redirection users when the matchup allows.
  - **Doubles-aware team completion:** Protect, Fake Out, speed control, redirection and spread moves are valued for team completion and exploration.
- **Training settings** (`autotrain.SETTINGS`), levels 0–10 with −/+ in the app, defined once in Python.
  - **Rewards:** winning, clean wins, fast wins, popular opponents, hard matchups.
  - **Training:** certainty (α 0.25…0.01), small improvements (δ₁ 10…2.5 points), unusual options, patience, keep my Pokémon (an extra margin before replacing one of your starting Pokémon).
  - **Defaults** reproduce v2.1 exactly.
  - **Changing settings:** on the setup screen, on a running training (pauses after its current battles and resumes) or on a finished one (it continues from the best team: `reopen`). Reset needs two presses.
- **Reward scoring:** with clean or fast wins weighted, each battle scores in [0, 1] (`battle_reward`). Screening uses fractional successes, and the paired test becomes a sign test on paired scores (`pair_counts` generalised; identical for win/loss). The final headline stays the plain win rate on held-out opponents.
- **Library: tournament teams** (Limitless open team sheets) for VGC formats, matched by regulation tag (Unicode-normalised tournament names, codes like `M-C`/`SVI`), with record and placing. Filtered with the "Tournament teams" tab; they also feed library usage and the opponent field.
- 19 new tests (159 in total). They cover:
  - settings defaults, directions and clamping;
  - rewards;
  - the sign test;
  - doubles telemetry;
  - the damage model (immunity, spread);
  - regulation tags;
  - tournament import.

### Changed
- `telemetry.parse` tracks active Pokémon per field position (`p1a`, `p1b`). In doubles, damage, faints and KOs were credited to the wrong Pokémon before. This affects blame, game plans and reports for doubles only.
- `capabilities` warns about foul-play/Metamon in doubles (singles-only engines); auto-train uses the heuristic bots there.
- Explicit auto-train parameters (CLI spec) take precedence over settings levels.

### Measured
- **Doubles bot** (Champions VGC Reg M-D, mirrored teams from open team sheets, 160 battles each, 0.06 s per battle):
  - 66.9% against poke-env's stock doubles heuristic;
  - 84.4% against the max-base-power bot;
  - 40/40 against the random bot.
- **Singles bot, same procedure** (Champions BSS Reg M-D, 0.05 s per battle): 64.4% against stock and 82.5% against max-power. The doubles bot is as strong relative to the same baselines, at the same pace.
- **Tournament import:** 378 complete Reg M-D teams from 40 recent tournaments in seconds.

## v2.1: end-user app — zero setup, auto-train, team builder, library (2026-12-04)

Design notes: `docs/DECISIONS.md` D48–D54. The app is rebuilt around one task:
pick a format and a team, press Start, get the best team found. Everything
expert moved to Settings → Show expert tools. The command line is unchanged
apart from the new `auto` command.

### Added
- **Zero setup** (`pokelab/bootstrap.py`). The backend installs Node.js (when needed), Showdown, the damage calculator and the icons on its own; the app only shows progress, with a Try again button.
  - **Showdown follows its latest version.** A newer build is prepared next to the current one in the background and switched in at the next start, before any battle runs. Sessions record the commit and flag drift as before.
- **Auto-train** (`pokelab/autotrain.py`, `pokelab auto --spec`). Format + 0–6 Pokémon + locks + opponents, then:
  - **fill** the team (usage stats, or the library for brand-new formats, or rules);
  - **climb** over every unlocked aspect: species, moves from the whole legal move pool, items, abilities, natures, EV/Stat-Point spreads, IVs, Tera. Usage-ranked options come first and off-meta options rotate across sweeps; changes are accepted only by the paired SPRT;
  - **routes:** rebuilds around the locks after a local optimum, with a paired duel between route and champion. It stops after 2 routes in a row without gain;
  - **final:** a fresh measurement against hold-out opponents, next to the user's own team. A time limit ends with the same final step, labelled as such.
- **Format data from the simulator** (`pokelab/appdata.py`, `teams_tool.js`):
  - every format's team and pick size, level rules, EVs vs Stat Points, Tera, item clause;
  - the legal species, items, abilities and natures, move pools, and final stats computed with the format's own formula (Champions included);
  - new formats get a "New" badge for 45 days; the newest regulation (now Champions Reg M-D) is marked current.
- **Pixel icons:** Showdown's menu sprites, downloaded to the data folder at first start (not redistributed). The app reads them through Tauri's asset protocol. The icon index includes the new Champions Megas.
- **Team library** (`pokelab/library.py`):
  - **Sources:** public replays (team preview; revealed moves, items, abilities, Tera and Mega Stones; full sets from open team sheets) and sample teams.
  - **Crawler:** polite and incremental.
  - **Browsing:** sort by most played, trending (7/30/90 days), highest rated or newest; filter by Pokémon, move or item.
  - **Usage stats** for formats Smogon has no statistics for yet (`library_usage`); the optimizer and game plans use them.
- **End-user UI:**
  - **Train:** a 3-step wizard (format, team, opponents and time) and the list of trainings;
  - **Training view:** progress, best team so far with stats, final result with an honest stopping statement, what changed, How to play it (game plan from the training's battles), and Advanced (every tested change with its paired numbers, routes, log);
  - **My teams;**
  - **Library;**
  - **More:** Replay review, Reading the numbers, Settings with expert tools.
- **Team preview for the bots:** matchup-based choice of the Pokémon brought and the lead. It was random, which in BSS (pick 3) meant three random Pokémon.
- 12 new tests (140 in total). They cover:
  - replay parsing (wildcard formes, Trick, Sleep Talk calls, Mega abilities, `[of]` attribution);
  - incremental crawling, sorting and filters;
  - private replays skipped;
  - library usage;
  - the icon index;
  - format classes;
  - bootstrap (installs only what is missing, icons never block);
  - the Showdown update switch;
  - request validation;
  - team completion and exploration with the real validator;
  - Stat-Point spreads.

### Changed
- `plan` uses the team library when a format has no Smogon statistics, and takes `--format` from the app. Lead rules are now always labelled observational, because bots choose their leads.
- `usage.load` remembers "no statistics for this format" for 6 hours instead of re-scanning Smogon's index every time.
- The API filters bot-process chatter from task logs and allows DELETE (My teams).

### Fixed
- The replay parser read `[from]move: X` (no space) as a regular move; called moves (Sleep Talk) no longer count as the set's moves.

### Measured
- **End-to-end run on Champions BSS Reg M-D** (15 min limit, small test parameters).
  - **Setup:** 185 replays read in 91 s; with no Smogon statistics yet, it learned how the format is played from 380 team appearances. It built a legal team around a locked Garchomp and assembled a field of 60 teams with 15 held out.
  - **Search:** 48 versions tested over two routes at about 90 battles per minute.
  - **Result:** 61.9% [41–82] in 30 fresh battles against the held-out teams.
  - **Game plan:** built from the training's 281 battles (23 rules survived FDR).

### Not done / limits
- **Doubles** formats (all VGC, including Champions VGC Reg M-D) are listed but not trainable yet: the bots play singles only. This is the next phase.
- **Library coverage:** only teams whose replays were saved publicly.
- **"Done" is a local optimum** with alternative routes checked, not a proof of the best possible team (see *How to read the numbers*).

## v2 Phase 6: desktop app, live view, exports, docs (2026-12-04)

Design notes: `docs/DECISIONS.md` D42–D47. Instead of the planned web UI, PokeLab
is now an installable desktop app (Windows NSIS, Linux deb/rpm/AppImage) built
the same way as Hapax. The command line, the Windows → WSL installer and the
Linux setup scripts keep working unchanged.

### Added
- **Desktop app** (`desktop/`): Tauri 2 shell + React UI with Hapax's design system.
  - **Screens:** Home, Team (editor + legality check), Train (optimize / build / novel, budgets), Results, Game plan (incl. the `--vs` lookup), Replay review, Activity, Setup, Settings, Reading the numbers.
  - **First start:** sets up a private Python 3.12 with the bundled `uv` in the user's data folder, then starts the lab engine. Later updates replace program files only (D44).
  - **Self-updates:** signed releases are published on every push to `main` (`.github/workflows/release.yml`, `docs/releasing.md`).
- **Live view** for running sessions (D46):
  - progress and battles per minute;
  - best-so-far teams with intervals, marked selection-biased until the fresh final round;
  - an allocation heat map (candidate × opponent);
  - how much more time would narrow the leader's interval.
- **Exports:** any candidate to Showdown's import format (copy), reports (HTML/Markdown) opened in the app or in the browser, the game plan and cheat sheet.
- **`pokelab api`**: a local HTTP API for the app.
  - Binds 127.0.0.1 only on an OS-chosen port and requires a per-launch token. Includes a parent-process watchdog.
  - Runs a whitelist of task kinds as `pokelab.py` subprocesses with live logs and stop, plus views for status, sessions, teams, settings, plans, reports and docs.
  - The window reaches it only through the app shell (D42, D43).
- **`pokelab components [install NAME] [--json]`**: Node.js (system ≥ 20, or portable 22.11.0 verified against SHA-256), Showdown (pinned commit, git or tarball, provenance kept in `.pokelab-commit`), @smogon/calc, foul-play and Metamon (Linux; via `setup/install-engines.sh`). The app's Setup page uses the same code (D45).
- **Docs:**
  - `docs/how-to-read-the-numbers.md` (also in the app);
  - the README and `docs/INSTALL.md` rewritten around the app;
  - `docs/releasing.md`;
  - `release-notes.md` (plain format, shown in the app's update notice).
- 20 new tests (130 in total; `pytest.ini` limits collection to `tests/`). They cover:
  - the task whitelist and path confinement;
  - no task kind reaching a ladder/login/challenge;
  - token, CORS and file-route escapes;
  - npm resolution for both Node layouts;
  - tarball provenance;
  - stale sessions;
  - ANSI stripping in task logs.
  
  Rust tests cover the update sync (keep user files, replace program files, prune stale modules).

### Changed
- `review` over the API refuses any URL that isn't a `replay.pokemonshowdown.com` replay (previously a non-replay URL fell through to the file check).
- `setup/install-engines.sh` uses the app's bundled `uv` when given (`POKELAB_UV`). It falls back to `uv venv` for foul-play when `python3 -m venv` is unavailable (Debian/Ubuntu without `python3-venv`).
- **Fixed:** `setup/install-engines.sh` lost every engine setting it wrote when `config/current.yaml` had no `engines:` section yet. An empty dict it had just created was replaced by a detached copy, so a fresh install built foul-play but never registered it. This affected the CLI path too.
- `server.ensure_dependencies` runs npm as `node npm-cli.js` next to the resolved node.
- `showdown.commit` reads `.pokelab-commit` for installs without `.git`.
- Two Phase 4 humanize tests are now marked as needing Showdown, so a checkout without it skips them instead of failing.

### Measured
- Linux `.deb`: 29 MB.
  - Installed from a clean profile, the app had its lab engine running 5 s after launch on a fast connection (Python 3.12 is a download of about 30 MB).
  - From the app's Setup tasks, Showdown installed in 2.5 min. foul-play built in under a minute with a warm Rust cache (expect 5–20 min cold), then installed into the app's data folder and registered itself.
  - The lab engine exits when the app closes.
- Test suite: 128 passed, 2 skipped (local server tests). Without Showdown or engines installed: everything that needs them skips, the rest pass.

### Not done / limits
- **Windows** builds only in CI and has not been run on a Windows machine yet. On Windows, foul-play and Metamon need the WSL install. The installer is not code-signed, so SmartScreen warns once.
- **macOS** has no build (it was not a target).
- **No PDF export:** reports print to PDF from the browser.

## v2 Phase 5: strategy engine (2026-12-03)

Design notes: `docs/DECISIONS.md` D36–D41.

### Added
- **`pokelab plan`**: a game plan (Markdown + HTML with an appendix of every surviving rule) and a **one-page printable cheat sheet**, built from the team's logged battles plus usage stats and damage calcs. It contains:
  - **Identity:** archetype, roles, win conditions (share of KOs in wins), *preserve* and *fine to trade early*.
  - **Team-preview table** for the top 25 threats and each archetype: best lead (shrunk win rate, Wilson CI, n), ✓ when it beats the other leads after FDR, and *keep healthy*.
  - **Threat cheat sheet:** answers ranked by calcs and speed, with @smogon/calc description lines, Scarf speeds, and logged KO / KO'd counts.
  - **Decision rules** (lead, Tera target and timing, alive at turn T, first to faint), mined per scope: all battles, vs each top threat, vs each archetype.
    - Fisher exact p with a Newcombe CI; "alive" rules use Mantel–Haenszel at equal material (same mons left on each side).
    - Benjamini–Hochberg runs over the whole family, and only survivors are shown, each with n, CI and q.
- **`pokelab plan --vs "six species"`**: an offline lookup from the prebuilt plan (likely sets, answers, speed order, leads vs similar teams, relevant rules). Standard library only, and it loads no network module.
- **`pokelab plan collect --budget 2h`**: plays the team with the humanlike pilot against the pool across the whole field, to give the plan humanlike data. `--pilot` chooses which battles a plan learns from.
- **`pokelab review <replay URL | file>`** for *finished* games only:
  - where the game left the plan: lead, Tera, mons lost too early, first faint;
  - the five turns where Metamon's strongest agent disagreed most (its probability of your move, its own choice, and the critic's advantage). This uses Metamon's own replay parser in its venv, and runs are reproducible.
- `@smogon/calc` `duel` op (best move each way, with the calc's description string).
- `scripts/plan_acceptance.py`; 20 new tests (110 in total). Fake-seat outcomes are now seeded per test, which fixes a flaky Phase 4 test (~7 % failure rate). The tests cover:
  - Fisher against exact arithmetic, Newcombe against the textbook example, and BH against known values;
  - Mantel–Haenszel bias, coverage and calibration;
  - feature extraction from fixture logs;
  - a planted effect being found, and FDR on null data;
  - every rule carrying n, CI and q;
  - parsing pastes, nicknames, typos and formes;
  - lookup contents, and `plan --vs` under 2 s with no network modules loaded;
  - review refusing live and unfinished games, and its divergence checks.

### Fixed during the phase
- **"Alive" rules were stratified by the material *difference*.** The null-data test found ~35 false discoveries per synthetic dataset, because 5-v-4 is not 2-v-1 and "X down" always means fewer mons left. Strata are now (my mons down, their mons down). On null data that leaves 1–2 stray discoveries over 10 datasets.
- **Delayed moves were scored as immediate hits.** Slowking-Galar was rated a Zamazenta answer via Future Sight, while the logs show 357 losses to 89 wins in that matchup. Delayed moves are excluded from answer scoring, and answers the logs contradict by more than 2:1 are demoted and marked.
- **The preview could recommend a lead below the matchup average** when only one lead had data. It now needs ≥ 3 leads with data, and flags significance.
- **Review turn numbers were off by one** (Metamon numbers by the state before the decision). Reviews were also not reproducible, because the team predictor samples hidden sets; they are now seeded and run with `PYTHONHASHSEED=0`.

### Measured
- **Sample team** (`teams/mine`: Slowking-Galar, Cinderace, Great Tusk, Kingambit, Kyurem, Zapdos): 2,650 logged battles (2,486 scripted pilot, ~160 Metamon pilots, 86 of them from `plan collect` with Abra). 1,253 rules tested, 140 survive at q = 0.10; the plan builds in 6–8 s.
  - **Preserve** Zapdos (+11 pts [+5, +18]), Kingambit (+10) and Kyurem (+7) at equal material.
  - **Trade early** Slowking-Galar (−17 pts [−22, −12]) and Cinderace (−8).
  - Leading Slowking-Galar is +7 pts overall (randomized leads).
- **Acceptance: PASS.** Every stored and rendered rule has n, CI and q (140 / 28 lines / 5 preserve items). All 32 preview rows have n and a CI. `plan --vs` takes at most 0.045 s wall-clock (limit 2 s).
- **Review** of a 75-turn Abra-piloted game: 40 s including model load. Kakuna agreed with 32 % of the decisions; the worst turn was switching Great Tusk out instead of Ice Spinner into Cresselia (advantage −277).
- The cheat sheet prints on one A4 page (headless Chrome PDF: 1 page).

## v2 Phase 4: humanized evaluation (2026-12-03)

Design notes: `docs/DECISIONS.md` D29–D35.

### Added
- **Policy strings for seats** (`engine[:agent][@key=value]`, e.g. `metamon:Abra`, `metamon:Kakuna@temperature=0.8`). Every battle stores the exact policy that played it. `calibrate`, `probe-caps` and sessions accept them.
- **Opponent pools** (`config/pools/`): `ladder-1500`, `ladder-1800`, `stress-test`. Each is versioned and hashed (`ladder-1500@v1#98f27c49`), its weights are labelled *modelled*, and each member's strength figure cites its source.
  - The loader refuses argmax policies as humanlike members: Metamon ensembles, temperature < 0.3, team-preview argmax.
  - `pokelab pools` lists the pools.
- **`pokelab humanize <session> | --team …`**: a resumable session that plays each finalist with a humanlike pilot (`metamon:Abra`, ~50 % GXE) and a ceiling pilot (`metamon:Kakuna`, ~71 % GXE).
  - Both pilots face the *same* hold-out opponent teams and pool policies, so the gap is a paired difference.
  - Reports per finalist: humanlike and ceiling win rates (Wilson CI), the paired gap (t CI), a forgiveness verdict, and humanlike win rate per opponent policy.
- **`pokelab report <humanize-session>`** writes Markdown and HTML.
- **Symbolic seats in search tiers**: `@humanlike`, `@ceiling`, `@pool`, `@pool:NAME`. They are drawn at plan time and persisted, so a resume replays them.
- **Memory-aware concurrency**: workers are capped so the Metamon seats of parallel battles fit in RAM (8 GB with Metamon on both seats → 1 worker).
- **Engine availability checks** before humanize sessions and per job batch, with a message naming the missing engine.
- `evaluation:` config block (pool, humanlike, ceiling, metamon_seat_mb).
- 18 new tests (policies, pools, must-sample rules, capability fallback, memory cap, paired humanize arms on the hold-out set, verdicts, small-sample CIs, symbolic seats, unavailable engines). 90 in total.

### Fixed
- **Metamon's `pokeagent` backend could not start** (upstream: `PokeAgentPlayer` is used but never imported). This affected Abra, the Kadabras, SmallRLGen9Beta and Minikazam. It is patched in our launcher; the upstream checkout is untouched.
- Small-sample gap intervals collapsed to a point (2 identical draws printed "+50 [+50, +50]"). Now the CI is t-based with an SD floor, and no CI or verdict is given below 10 draws.
- `capabilities` treated `metamon:Abra` as an unknown engine; it now falls back to the engine's probes.
- `sessions`: the stale threshold is 15 min, so a slow Metamon batch isn't flagged.

### Measured (dev sandbox: 2 cores, 8 GB)
- Agents vs scripted, 6 battles each (after the backend patch):

  | agent | won | battles/h | peak RSS |
  |---|---|---|---|
  | Abra | 6/6 | 236 | 1.7 GB |
  | SmallRLGen9Beta | 5/6 | 357 | 1.4 GB |
  | Kadabra3 | 6/6 | 312 | 1.6 GB |

- Humanize throughput: ~150 battles/h, with Metamon on both seats and 1 worker (memory-capped).
- **Acceptance** (humanize the 5 Phase 3 rain finalists, `ladder-1500` pool, 115 min, 272 battles): **PASS**. The report shows humanlike vs ceiling for each finalist.

  | finalist (besides Pelipper + Barraskewda) | humanlike | ceiling | gap (paired) |
  |---|---|---|---|
  | Iron Treads, Walking Wake, Hatterene, Iron Valiant | 67.9 % [49–82] | 76.9 % [58–89] | +11.5 [−19, +42] |
  | Kyurem, Ting-Lu, Hatterene, Iron Treads | 53.8 % [36–71] | 78.6 % [61–90] | +23.1 [−7, +53] |
  | Gholdengo, Great Tusk, Samurott-H, Zapdos | 78.6 % [61–90] | 88.5 % [71–96] | +7.7 [−23, +38] |
  | Gholdengo, Great Tusk, Samurott-H, Ting-Lu | 42.9 % [27–61] | 53.6 % [36–71] | +10.7 [−18, +39] |
  | Raging Bolt, Corviknight, Iron Treads, Iron Valiant | 71.4 % [53–85] | 96.2 % [81–99] | +19.2 [−11, +50] |
  | **all five, pooled** | | | **+14.4 [+2.2, +26.6]**, 66 draws |

  - Each team has 13–14 paired draws and n ≈ 26–28 per arm, so every per-team verdict is *unclear*. Pooled, the precise pilot is significantly better: these rain teams reward precise play.
  - **Cheap-tier rankings mislead.** The Raging Bolt team went 16/16 against the scripted bot but 1/8 against Abra. Phase 3 ranked finalists with scripted opponents only; that ranking and the humanlike ranking disagree.
  - Power: the per-draw SD is ≈ 0.55. Separating a 15-point gap from 5 points per team needs ~120 draws (~480 battles) per team, about 4 h per team on this sandbox and less on a 16 GB / 8-core desktop.

## v2 Phase 3: generators (2026-12-02)

Design notes: `docs/DECISIONS.md` D22–D28.

### Added
- **Constraint DSL** (`config/constraints/*.yaml`, `constraints.py`): must-include, bans (species / items / moves), archetype, role counts, max low-usage mons, Tera policy, field locks. Violations are reported in plain words.
  - `pokelab check-team --team F --constraints C` shows legality, roles per mon and violations.
- **Damage-calc pre-filter** (`calc.py` + `js/calc_tool.js` on `@smogon/calc` 0.12.0, `prefilter.py`): answers / threatened / cohesion / role coverage against the top-20 usage threats, Champions Stat Points included. Teams it rejects cost no battles. Without `@smogon/calc` it falls back to cohesion + roles.
- **Legality-aware mutations** (`mutate.py`): species swap from teammate conditionals, set component from usage, speed-benchmark retune, core crossover. All are validated by Showdown and repaired toward the constraints.
- **`train --mode build --constraints F`** and **`train --mode novel`** (`generate.py`): resumable MAP-Elites sessions.
  - Niches: archetype × speed profile × hazard stance.
  - Tiers: t1 (cheap) → t2 (top 25 % + one audit promotion) → a final tier of *fresh* battles that the reported CIs come from.
  - The final tier is sized from the remaining budget, and engines can differ per tier.
  - Spearman ρ between fidelities, with bootstrap CIs, is shown in `status`. Promotion widens when the cheap tier disagrees.
  - `novel` reports ladder-expectedness (geometric-mean usage of the team's species).
- **Optimize: species swaps and blame order** (`blame.py`):
  - Slots are visited most-blamed first, using faint order in losses, damage balance, KOs and idleness from the session's own telemetry.
  - Up to 3 species-swap neighbours per slot are scored by cohesion plus checks of the species that beat us. At most 2 swaps are accepted per session.
- `pokelab export <session> --key K [--out F]`.
- `scripts/recovertest.py`: Phase 3 acceptance (b).
- Installers run `npm install` in `pokelab/js`, and `--doctor` checks `@smogon/calc`.
- 14 new tests, 72 in total:
  - Spearman and its CI;
  - constraints and locks;
  - blame ordering;
  - species parsing;
  - mutation legality under constraints;
  - swap scoring;
  - pre-filter fallback;
  - a fake-engine build session;
  - **interrupted-and-resumed build = uninterrupted build**;
  - the pooling regression.

### Fixed
- **Screening was biased against every challenger (since Phase 2).** Flat Beta(1,1) priors per opponent put unseen matchups at 50 %, so lightly measured candidates looked worse than a well-measured incumbent. In the first recovery run, every slot was pruned and nothing was ever challenged: FAIL. Posteriors now pool across opponents (D28).
- Job worker threads read candidate teams through the main thread's sqlite connection. Generation creates many new candidates, so this crashed the first 1-hour build acceptance run after ~40 min (`sqlite3.InterfaceError`). Team files and opponents are now materialised on the main thread before jobs are submitted, and candidate reads are locked.
- Lazily built helpers drew from the session RNG, so a resumed session diverged from an uninterrupted one. They are now seeded from the session id (D27).
- Out of screening budget, a challenge now needs P(> incumbent) ≥ 0.5, and the screening budget scales with the number of neighbours.
- README: the scripted engine *does* use Tera/Mega/Z/Dynamax since Phase 0.5.

### Measured (dev sandbox, 2 cores, scripted vs scripted)
- **Acceptance (a), constrained build** (rain example, `--budget 1h`): **PASS**, with 5 distinct legal teams, each with a CI from 252 fresh final battles:
  - 66.2 % [59.7–72.7]: Pelipper, Barraskewda, Iron Treads, Walking Wake, Hatterene, Iron Valiant
  - 60.5 % [54.0–67.1]: Pelipper, Barraskewda, Kyurem, Ting-Lu, Hatterene, Iron Treads
  - 60.3 % [53.4–67.1]: Pelipper, Barraskewda, Gholdengo, Great Tusk, Samurott-Hisui, Zapdos
  - 59.3 % and 54.8 % for two more.

  All five pass `check-team` (legal, constraints OK). The run took 5,256 battles over 11 generations; 126 teams were evaluated and 6 niches filled. The sandbox machine rebooted at minute 49. `resume` recovered 4 battles finished by interrupted jobs and completed the final tier. Audit: 0 duplicated battles, 0 jobs over target. (An earlier attempt crashed at minute 23 on the threading bug above.)
- **Fidelity, measured honestly:**
  - Pre-filter vs 12-battle t1: ρ = 0.17, 90 % CI [0.01, 0.32], n = 116.
  - t1 vs t2: ρ = 0.07 [−0.13, 0.27], n = 63.

  Among teams that already satisfy the rain constraints, a 12-battle tier cannot separate them, so the session promoted more (as designed). Most of the useful signal came from t2 and the final tier. Next step: a larger t1, or Thompson allocation in place of fixed tiers.
- `--mode novel` smoke (260 battles): off-meta teams in sun, snow and bulky-offense niches with ladder-expectedness 0.035–0.068. CIs are ±20–25 points at n = 20, as expected for a smoke budget.
- **Acceptance (b), recovery:** the sample team was weakened (Kyurem Choice Specs → Lagging Tail).
  - Blame moved Kyurem from 5th to 2nd in visit order (−0.22 → +0.28).
  - SPRT accepted "Lagging Tail → Choice Specs" after 294 pairs (70 vs 37 discordant), 17 min in. It also accepted Cinderace Court Change → Sucker Punch (796 pairs, 161 vs 119).
  - 5,768 battles in 60 min. **PASS.**
- Known cost: screening's P(best > incumbent) is selection-biased upward (best of ~13), so nearly every slot now goes to an SPRT challenge (~220–800 pairs each). That is cheap at the scripted tier and expensive with Metamon. Winner's-curse-corrected pruning is on the list.
- Mutations: 39/40 legal before repair. Pre-filter: 0.46 s for 7 teams.

## v2 Phase 2: sessions and statistics (2026-12-02)

Design notes: `docs/DECISIONS.md` D17–D21.

### Added
- `pokelab train --mode optimize --budget 2h | --battles N`, `pokelab resume <id> [--budget 1h] [--remeasure]`, `pokelab sessions`, `pokelab status <id>`.
  - Time or battle budgets, kill-safe checkpoints after every job, recovery of battles finished by killed jobs, and meta-drift warnings on resume.
  - The status view shows best so far with CI, the original, the accepted changes with their SPRT evidence, battles by purpose, and how much more time would narrow the champion's CI to ±2 points (from calibration).
- `seqstats.py`:
  - paired, opponent-sampled **SPRT** with FPR ≤ α guaranteed;
  - Beta posteriors and **top-two Thompson** allocation;
  - objectives: mean, mean − λ·CVaR, worst;
  - weighted estimates, paired deltas, and `simulate_sprt`.
- `pokelab sprt-sim`: false-positive rate / power / expected pairs for your SPRT settings.
- Optimize mode (v13's coordinate descent, re-founded):
  - per slot, legal single-change neighbours from `space.yaml` or, new, from usage stats (items, Tera, spreads, single-move swaps);
  - Thompson screening;
  - an SPRT challenge on fresh battles;
  - lineage of every team version in `session_candidates`.
- `pokelab confirm <optimize-session> [--n 20]`: champion vs original on the hold-out split. The delta reported comes from this run only.
- `pokelab ablate [--team F] [--filler replacement|dead] [--n 4]`: causal per-slot value.
- `scripts/killtest.py`: Phase 2 acceptance (SIGKILL mid-run → resume → audit lost/duplicated battles).
- 12 new tests, 58 in total:
  - FPR ≤ α on simulated data;
  - power;
  - CVaR and objectives;
  - Thompson allocation;
  - RNG and budget persistence;
  - a split session making the same decisions as a single one;
  - orphan recovery.

### Changed
- The Tk Optimize tab now starts a resumable session with a time budget. v13's `optimize.coordinate_descent` and its non-overlapping-CI rule are kept in `optimize.py` for reference but unused, because they were biased and almost never accepted anything. v13's lead-order neighbours are not searched in v2 yet; team preview and leads are Phase 3/5 work.
- `runner.BatchRunner` can run individual jobs (`jobs_only`, `play_job`), and `seat_map` records the job and the peer username, so interrupted jobs can be audited.
- `server.logs_root` can point battle-log discovery elsewhere (tests).

### Fixed
- Shared sqlite connection used from several threads ("database is locked"; likely the cause of the intermittent `int() ... NoneType` shard failure).

### Measured (dev sandbox, scripted vs scripted, 2 workers)
- Optimize session: incumbent 70.2% [64.9–75.4] after 304 battles; ~100 battles/min.
- Kill test: SIGKILL at 50 s with 2 jobs in flight; resume recovered 2 finished battles from server logs; audit: 258 recorded = 258 server-logged, 0 lost, 0 duplicated. Repeated: PASS.
- Ablation (1 battle per opponent, 322 battles): runs end to end. CIs are ±20 points at that n, as expected, so use `--n 10`+ for real conclusions.

## v2 Phase 1: data and meta model (2026-12-02)

Design notes: `docs/DECISIONS.md` D12–D16.

### Added
- `usage.py`: chaos stats as probabilities (P(species), P(B|A), per-species distributions), newest month auto-detected, closest cutoff (default **1500**, the target band), cached per month; pkmn sample-team fetch with a 24 h cache.
- `synth.py`: **cohesive** team synthesis (sequential species draws from `Teammates` conditionals), coherent sets (spread leaning, Choice rules, Item Clause), names from the simulator, **validated with repair**. Also `set_candidates()` for usage-derived set options per species (the Phase 3 search space).
- `roles.py`: explicit role tagger (hazards, removal, pivot, setup, recovery, wall, priority, speed control, weather, screens, …) and archetype classifier.
- `field.py`: the **weighted opponent field**: pkmn sample teams + synthetic teams, modelled archetype shares, per-team weights, a **stratified hold-out split**, persisted in SQLite (`fields`, `field_teams`) and as files under `teams/fields/<id>/`, plus a Markdown field report.
- `js/teams_tool.js` + `sdtools.py`: one long-lived node process for import/export/pack/validate/name lookups (~60 validations/s instead of ~1).
- CLI: `build-field [--format F] [--n 40] [--seed S] [--holdout 0.25] [--cutoff C]`, `field [--id X]`, `candidates --species "Great Tusk"`, `probe-caps --engine all`.
- Runs can target a field (`teams: {field: latest}`): only the search split is used, and matchups record weight and archetype. Reports lead with the **field-weighted win rate** (with CI) and a by-archetype table; the unweighted rate is still shown.

### Fixed
- 13 of 21 pkmn sample teams were wrongly rejected, because JSON sets omit default IVs. Defaults are now filled before validating.
- `metateams` / `meta.build_library` now writes validated cohesive teams. v13's independent-species synthesizer is kept in `meta.py` but unused, because its teams failed validation.
- The team browser installs pkmn API teams directly (no pokepaste round trip) and lists Champions OU.
- Shard failures now log the last traceback frames.

### Measured
- gen9ou field (`gen9ou-1500@2026-11`, 568,176 battles): 21 real + 42 synthetic, 46 search / 17 hold-out. 110 synthesized: 89 legal first try, 21 repaired, 0 discarded.
- Champions OU field (`gen9championsou-1500@2026-11`, 71,011 battles): 7 real + 40 synthetic, 36 search / 11 hold-out, 0 discarded.
- Bulk check: 200/200 synthesized teams valid for both formats.
- First field run (scripted vs scripted, 4 battles per team, 184 battles): field-weighted 65.6% [58.6–72.6] vs unweighted 67.0%.

## v2 Phase 0.5: gimmicks on every engine (2026-12-02)

See `docs/DECISIONS.md` D11.

- Scripted/subproc heuristic now uses **Tera** (it never did: poke-env lost the Tera type), **Mega**, **Z-Moves** and **Dynamax**. Measured Tera 6/6, Mega 4/4, Z 4/4, Dynamax 4/4 in probes. `kind: heuristic_stock` keeps the original.
- **foul-play**: one poke-engine build per format family (`engines.foulplay.builds`), selected automatically per format; installers build `terastallization` and `champions`. Mega confirmed in Champions.
- **Metamon plays Champions OU** through a gen9ou policy: format alias, auto-Mega, dex augmentation from the installed Showdown (93 missing species incl. new Megas), and Mega-aware parsing. 6/6 battles completed, Mega in 4/6. Labelled out of distribution.
- `probe-caps` now prefers a real, legal team from `teams/meta/<format>/` that carries the mechanic's item, and has probe teams for Z-Moves and Dynamax. The format-mechanics cache is keyed by the probe script's hash too, so rule fixes take effect immediately. BDSP formats no longer claim Dynamax.
- Sample-team downloads need a User-Agent (data.pkmn.cc answers 403 to Python's default).

## v2 Phase 0: Stabilize (2026-12-02)

Goal: every seat combination works, every battle is counted exactly once, the humanlike engine exists, and estimates come from this machine. Design reasoning is in `docs/DECISIONS.md` (D1–D9).

### Fixed (bugs in v13)
- **Mixed seats hung** (`scripted` vs `foulplay`, either direction). All engines now share one `Seat` contract and pair by challenge. The acceptor starts first and the server confirms it is online before the challenger starts (D2).
- **foul-play stalled after one battle** against a fast challenger. The challenge loop now re-sends a challenge if no battle starts (D2).
- **External-engine battles were double-counted** (worker log + recorder + mtime-globbed server logs). Now one server log = one row, idempotent (D1).
- **Per-Pokémon telemetry was silently empty.** The recorder overwrote each log with `|deinit`, and the server-log glob used an outdated file name. Telemetry now comes straight from the server log of every battle (D1).
- **Battle ids collided after a server restart** (room ids restart at 1), so new battles were dropped by `INSERT OR IGNORE`. Ids now include a seed hash.
- **Battles finished before a crash were lost** and re-played. Partial shards are now recorded and resume plays only the remainder.
- **Metamon was advertised but missing.** The installer's Metamon step was empty, and `--probe-metamon` had no handler, so the installer launched the GUI mid-install. Both are implemented (D5).
- **foul-play was built without Tera.** `--features poke-engine/gen9` is gen 9 without Tera, and the installer did not pin foul-play's poke-engine version. It now builds the pinned version with `terastallization`, records the feature, and preflight checks it against the format (D6).
- **`MECHANIC_GAP` was wrong** (flagged gen 8 OU Dynamax, which is banned; missed Champions Megas). Replaced by simulator queries plus engine probes (D4).
- **The packer dropped Tera types.** `_pack_fallback` (used before poke-env is installed) wrote the Tera field in the wrong place. It now matches `pokemon-showdown pack-team` (tested).
- **The default config required foul-play** (`my_seat/opp_seat: foulplay`), so a core-only install failed preflight. Defaults are now `scripted`.
- **`batch.workers` was ignored.** Shards now run in parallel.
- **Scratch configs could overwrite `config/current.yaml`** (optimizer/preflight) (D8).
- **The `--no-security` server listened on all interfaces.** It is now bound to 127.0.0.1 (D9).
- **Every optimizer evaluation re-validated every meta team with a new node process.** Validation is now cached per (team, format, Showdown commit).
- `teams.validate` used `node` from PATH instead of the discovered binary.

### Added
- `metamon` engine: Metamon's own `evaluate --eval_type challenge`, per-seat agent/checkpoint, sampling temperature (default 1.0, never argmax), team-preview checkpoint and argmax option, and one-team custom TeamSets. Includes a CPU sliding-window attention fallback so Gen 9 checkpoints load without flash-attn (D5).
- `subproc` engine: the poke-env heuristic in its own process. It is the reference external engine for tests, and it uses more cores than in-process seats.
- `pokelab calibrate --engine X [--vs Y] [--workers N] [--n B]`: measured battles/hour and peak RSS per seat, stored in SQLite and used by every estimate (D7).
- `pokelab probe-caps --engine X [--format F]` and `pokelab caps`: the engine × format × mechanic matrix (D4).
- `pokelab probe-metamon`, `pokelab formats` (from the server), and new-style commands (`python pokelab.py <command>`). `--cli <command>` still works.
- `setup/install-engines.sh`: one engine installer shared by native Linux and WSL. It uses `uv` for per-engine Python versions and builds foul-play per format family. `setup.sh` accepts `--full` / `--engines` and prints dnf/apt/pacman/zypper/brew hints.
- `fix-engines.sh --metamon` and `--foulplay-feature F`.
- The `battles` table records format, players, side, end type, source, engines, team ids and shard. New tables: `calibration`, `capabilities`, `format_cache`. Migrations are additive, so v13 databases open unchanged.
- `tests/`: 33 tests covering stats reference values, pack/export round trips against Showdown, the server-log parser on shipped real logs, idempotent recording, runner pairing/crash/resume/fallback with a fake engine, the attention shim, and live mixed-seat battles.

### Changed
- `recorder.py` (spectator socket) is no longer started by the runner. It is kept in the tree but unused (D1).
- `scripted.calibrate` (random-battle-only rate) is superseded by `pokelab calibrate`. The old function remains for the smoke test.
- `COMMON_FORMATS` is now only an offline fallback. The UI lists the server's own formats (v13 still offered `gen9vgc2026regi`, which no longer exists).

### Measured (Phase 0 acceptance, dev sandbox: 2 vCPU, 8 GB RAM, no GPU; NOT your machine)
All runs used `gen9ou`, my team vs 2 sample teams × 10 battles, Showdown `fa76963`.

| pairing | battles | distinct rows | per-mon rows | result |
|---|---:|---:|---:|---|
| scripted vs scripted | 20 | 20 | 240 | 11/20 wins |
| scripted vs foul-play (100 ms search) | 20 | 20 | 240 | 1/20 wins |
| Metamon Kakuna vs Metamon Kakuna (CPU, shim) | 20 | 20 | 240 | 13/20 wins |

`pokelab calibrate` on the same sandbox (startup included, small n, so indicative only):

| pairing | workers | battles/h | s/battle/worker | peak RSS per seat |
|---|---:|---:|---:|---|
| scripted vs scripted | 1 | 5,028 | 0.72 | in-process |
| scripted vs scripted | 2 | 9,273 | 0.78 | in-process |
| subproc vs subproc | 2 | 8,472 | 0.85 | 84 MB |
| scripted vs foul-play | 1 | 257 | 14.0 | 185 MB (foul-play) |
| Metamon vs scripted | 1 | 611 | 5.9 | 1,802 MB (Metamon) |
| Metamon vs Metamon | 1 | 125 | 28.8 | 1,802 MB each |

Capability probes (gen9ou, 4–6 battles each): foul-play used Tera (2/4 battles), Metamon used Tera (3/4), and **the poke-env heuristic never used Tera** (0 of 63 seat-battles overall). In gen9championsou, foul-play (champions build) Mega Evolved in 4/4 battles, the heuristic in 0/4, and Metamon cannot play the format.
