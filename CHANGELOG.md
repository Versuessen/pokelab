# Changelog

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
