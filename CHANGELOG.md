# Changelog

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
