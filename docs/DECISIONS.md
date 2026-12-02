# Design decisions

One paragraph per significant decision, newest last. Each says what was decided, why, and what it costs.

## D1. Showdown's server logs are the only record of a battle result (Phase 0)

v13 recorded results from three sources at once: the engine's stdout (`Winner:` lines), a spectator websocket (`recorder.py`), and server log files globbed by mtime. For external engines it attached all three to the same battle, so every foul-play battle was counted twice after `analyze`, and the glob could pick up another run's files. The recorder also overwrote each finished log with an 8-byte `|deinit` line, so per-Pokémon telemetry silently produced nothing (0/12 battles ingested in a v13 test run). The server log glob looked for `battle-gen9ou-*.log.json`, but current Showdown writes `logs/<YYYY-MM>/<format>/<date>/gen9ou-N.log.json`, so it never matched. With `logchallenges` on, Showdown writes one JSON file per finished battle containing the winner, both usernames, both teams, the PRNG seed, the full protocol log and the end type. That file is identical whichever engine played. It is now the single source: one file is one `battles` row, keyed by `room id + hash(seed)`. Room ids restart at 1 when the server restarts, so a room id alone would collide. Engine stdout is used only as a fallback when the server writes no logs, and in that case the run says so loudly. Cost: PokeLab depends on `logchallenges`, which `ensure_config()` already sets.

## D2. Every seat plays by challenge; the acceptor goes first, and the server confirms readiness (Phase 0)

v13 had two code paths: in-process scripted-vs-scripted, and an external path that never started a scripted seat. That path hung on any mixed pairing. Now every engine implements the same `Seat` contract and every pairing runs the same way. The opponent seat starts as the acceptor. The runner asks the *server* whether that username is online (`/cmd userdetails` returns `"rooms": false` for absent users), then starts my seat as the challenger. Readiness no longer depends on grepping each engine's log for words like "waiting". The challenger sends one challenge at a time and re-sends if the battle has not started after 12 s (`engine_shims/challenge_loop.py`). foul-play re-arms slowly between battles, and poke-env's own loop fired the second challenge before foul-play was listening again, which stalled the pair after battle 1.

## D3. My seat is always the challenger, so it is always p1 (Phase 0)

Showdown makes the challenger `p1`. Singles mechanics do not depend on the side (speed ties are random either way), so this does not bias win rates. It is recorded per battle (`battles.my_side`) so it can be checked later rather than assumed.

## D4. Mechanics come from the simulator, engine support comes from playing (Phase 0)

`MECHANIC_GAP` inferred mechanics from the gen number and was wrong both ways. Gen 8 OU bans Dynamax (Dynamax Clause), so the warning there was spurious. Gen 9 Champions has Megas and no Tera, and was unflagged. Gen 9 National Dex has Megas and Z-Moves. `js/format_info.js` now asks the installed simulator: it reads the format's rule table and its battle actions, and checks whether any enabling item is legal by validating a set in-process. Whether an *engine* uses a mechanic is measured by `pokelab probe-caps`, which plays a few engine-vs-scripted games and counts `|-terastallize|`, `|-mega|` and similar events from the engine's side. "not_used" means not observed in N battles, which is evidence and not proof. The run warning says exactly that.

## D5. Metamon runs on Python 3.11 in its own venv, launched through a small shim (Phase 0)

Two facts were found by installing it, not by reading docs. First, amago (Metamon's RL library) calls `random.randint` on `1e10`, a float that Python 3.12+ rejects, so Metamon crashes at startup on Ubuntu 24.04's and Fedora 44's default Python. The installer uses `uv` to provision a private Python 3.11 for Metamon's venv only. Second, every Gen 9 capable checkpoint (Kakuna, Kadabra2–4, Superkazam, Abra, SmallRLGen9Beta) is configured with amago's `FlashAttention` and a sliding window. flash-attn builds only for NVIDIA CUDA (and some AMD Instinct parts), so these models refuse to load on a CPU or a Radeon RX 9070 XT. `engine_shims/metamon_launch.py` swaps in a plain-PyTorch implementation with the same semantics (causal, window `(W, 0)`, in-place kv-cache writes). It is tested against brute-force attention and incremental decoding (`tests/test_attention_shim.py`, max error 2e-7), and it activates only when flash-attn is absent. The remaining difference is numeric: flash-attn computes in bfloat16 and the shim in float32. The seat uses Metamon's own `evaluate --eval_type challenge` entry point rather than private APIs. Its flags are verified by `pokelab probe-metamon` against the installed package, so a future CLI rename fails loudly in the probe.

## D6. foul-play is built per format family, and PokeLab records which build it has (Phase 0)

poke-engine 0.0.48's cargo features are `gen1`–`gen9`, `terastallization` (= gen 9 *with* Tera) and `champions`. v13's installers built `--features poke-engine/gen9`, which is gen 9 *without* Tera, and they installed the latest poke-engine instead of the version foul-play pins. Both fail silently. The installer now builds the pinned version with `terastallization` for gen 9, writes the feature into config, and preflight refuses a mismatch with the format. Champions needs a second build (`.venv-foulplay-champions`). With it, foul-play Mega Evolved in 4/4 Champions probe battles.

## D7. Estimates come from measurements on this machine (Phase 0)

`SEC_PER_BATTLE` constants are gone. `pokelab calibrate --engine X [--vs Y] --workers N` plays a short real batch and stores wall time, battles/hour and peak resident memory per seat in the `calibration` table. Every time estimate reads it, preferring the exact pairing and otherwise the slower seat's self-play number. With nothing measured, the estimate says "uncalibrated" instead of inventing a number. RAM is measured because on a 16 GB machine it is the binding constraint for Metamon: one Kakuna process is ~1.7 GB resident on CPU.

## D8. Scratch configs never write to disk (Phase 0)

`Config.save()` with no path used to write `config/current.yaml`. Preflight saves discovered foul-play settings, and optimizer candidates are scratch configs, so an optimizer run could overwrite the user's settings with the last candidate's team and run id. A `Config` built in code now has no path and `save()` is a no-op unless a path is given.

## D9. Server binds to 127.0.0.1 (Phase 0)

Showdown's default `bindaddress` is `0.0.0.0`, so v13's `--no-security` server was reachable from the whole network despite the "localhost only" promise. `ensure_config()` now sets `exports.bindaddress = '127.0.0.1'` (configurable as `server.bindaddress`). WSL2's localhost forwarding still lets Windows reach it.

## D10. Seeded battles exist, but only on the stdin simulator (Phase 0 finding, used in Phase 2)

Verified on Showdown `fa76963`. `pokemon-showdown simulate-battle` honours `>start {"seed": "sodium,<32 hex>"}`. Two runs with the same seed, the same teams and the same choices produce byte-identical logs, and a different seed diverges (1,404 differing lines in a test). Random-battle *team generation* is not controlled by that seed. The websocket server picks its own seed, so seeding helps only seats that run in-process against the stdin simulator, not Metamon or foul-play. Seeded pairs also share randomness only until the two compared teams make different choices; after that the RNG streams desync. Phase 2 will measure the actual paired correlation before claiming any variance reduction.

## D11. Gimmicks: patch the bots locally instead of accepting "indicative only" (Phase 0.5)

Tera and Mega matter too much to gameplay to leave unmodelled, so every engine was patched locally where it fell short. Each patch keeps the engine's own decision about *which* move to use and only fixes how the mechanic is applied.

- **Scripted heuristic** (`engine_shims/heuristic_player.py`). poke-env 0.15 drops the Tera type from the request (it stores `canTerastallize: "Water"` as a boolean), so its Tera rule never fired: 0 of 63 battles. The stock heuristic also never sets `mega=`/`z_move=` on its orders. The patched player reads the Tera type from the request and adds Mega (always, on the holder's first attack), Z-Moves (target ≥ 50% HP or last mon) and Tera (poke-env's own score, plus always on the last mon). Measured: Tera 6/6, Mega 4/4 (gen9championsou and gen7ou), Z 4/4 (gen7ou), Dynamax 4/4 (gen8anythinggoes). The stock player remains available as `kind: heuristic_stock`.
- **foul-play.** Its Champions support is real but needs a separate poke-engine build. Builds are now registered per feature (`engines.foulplay.builds`), the right one is chosen per format automatically, and `setup.sh --full` builds both. Measured: Mega 4/4 in Champions probes, and 3/6 battles in a real Champions OU run (in the others the holder never attacked). foul-play does not support Z-Moves or Dynamax. Neither appears in gen9ou or Champions, and gen8ou bans Dynamax.
- **Metamon in Champions** (`engine_shims/metamon_launch.py`). No Metamon policy was trained on Champions, and its action space has no Mega action. Four patches let a gen9ou policy play it. (1) A format alias, the same mechanism Metamon uses for `gen9oulongtimer`, sends the real format to the server while the policy sees `gen9ou`. (2) Auto-Mega: the policy's chosen move gets the Mega flag when the holder can Mega Evolve. (3) Metamon's frozen dex (and its vendored poke-env's dex) gain the 93 species missing from Champions, dumped from the installed Showdown (`js/dump_dex.js`). Without that, the battle froze on `Golisopod-Mega`. (4) Its parser accepts `|-mega|`; it raised `SoftLockedGen` on every Mega, because the form change itself already arrives via `|detailschange|`. Measured: 6/6 battles completed, Mega used in 4/6. **These results are out of distribution**: a gen9ou policy playing Champions species and Stat Points. Preflight says so, and the report must too. Metamon still cannot play Champions UU/Ubers-like formats beyond the same proxy, or any non-OU tier.

## D12. Usage stats are read as probabilities, at the 1500 cutoff (Phase 1)

The chaos JSON is used as probabilities, checked against the real file: `usage` is P(species on a team) and sums to 6; `Teammates[B]/count(A)` is P(B | A); move values sum to 4×count. The default cutoff is 1500 because the target is the 1500–1800 ladder; 1695 is Smogon's "OU standard" and leans toward stronger players. The cutoff (`meta.cutoff`) and the month are stored in every field, and the closest available cutoff is used when the exact one does not exist.

## D13. Synthetic teams: a co-occurrence model plus the real validator (Phase 1)

Species are drawn sequentially. The first is drawn by usage; each next one by the geometric mean of P(candidate | each teammate so far), smoothed 5% toward plain usage, so that one rare pairing cannot dominate. Sets are drawn from that species' own distributions, with three coherence rules:
- spread leaning (physical vs special, from EVs, then nature) down-weights moves of the other category ×0.1;
- no status moves behind a Choice item (except Trick, pivots and the like);
- distinct items under Item Clause.

These rules matter because per-species marginals mix different sets of the same species. Every id becomes a name through the simulator. Every team goes through Showdown's validator in-process (one node process, ~60 validations/s): blamed mons are resampled, then replaced, and anything still illegal is discarded and counted. Measured on 200 teams each, gen9ou: 156 legal first try, 44 repaired, 0 discarded. Champions OU: 176 / 24 / 0 (before the Item Clause rule, 51 of 200 were discarded).

## D14. Field weights = modelled archetype share ÷ teams of that archetype (Phase 1)

Smogon publishes no archetype usage. PokeLab estimates the mix by sampling 600 teams from the co-occurrence model and classifying each with `roles.py` (plain, ordered rules: weather, trick room, stall, hyper offense, balance, bulky offense). The resulting shares are labelled *modelled* everywhere. Synthetic teams fill per-archetype quotas proportional to those shares, with at least 2 for any archetype at ≥3%, so both splits can hold it. Each team's weight is its archetype's share divided by the number of teams of that archetype in its split, renormalised over the archetypes the field covers. The headline metric is Σ wᵢ·pᵢ with a normal-approximation CI using Var = Σ wᵢ² p̃ᵢ(1−p̃ᵢ)/nᵢ, where p̃ = (wins+1)/(n+2) so that a 0/10 matchup still counts as uncertain. Known weakness: the classifier's default bucket (bulky offense) absorbs ~55% of teams, so the shares are only as good as the rules. Phase 3's role tagger will refine them.

## D15. Hold-out split: stratified by archetype, fixed seed, at field build time (Phase 1)

Within each archetype with ≥ 2 teams, a quarter (at least one) goes to hold-out; single-team archetypes stay in search. The split is stored with the field, so search can never see hold-out teams. A run uses only the search split unless `teams.use_holdout: true`, which is reserved for confirmation runs (Phase 2).

## D16. Sample teams: pkmn teams API first, fill default stats before validating (Phase 1)

`data.pkmn.cc/teams/<format>.json` replaces forum scraping as the primary source. The scraper and the v13 seed list remain as fallbacks. The API's JSON omits default stats (`"ivs": {"atk": 0}` means the other five are 31), and Showdown's validator read the missing IVs as imperfect. That rejected 13 of 21 gen9ou sample teams ("must have at least three perfect IVs"). `teams_tool.js` now fills default IVs/EVs before validating, packing or exporting: 21/21 valid. The API also returns 403 to Python's default User-Agent, so PokeLab sends its own.

## D17. Acceptance = paired SPRT on fresh battles, with bounds that guarantee α (Phase 2)

A change is accepted only by a Wald SPRT on *paired* battles: candidate and incumbent each play the same opponent, with the opponent drawn by field weight. Only discordant pairs count. Under "no difference", a discordant pair favours the candidate with probability exactly ½, whatever the opponent mix, so the null is exact. The defaults are δ0 = 0, δ1 = +5 win-rate points, α = 5 %, β = 20 %, truncated at 1,500 pairs; truncation means "not shown better", so the incumbent stays. Wald's classical thresholds only bound the false-positive rate by α/(1−β) = 6.25 %, and simulation with δ1 = 10 points produced 6.3 %. PokeLab therefore uses the conservative thresholds ln(1/α) and ln β, which guarantee FPR ≤ α. Measured over 40 heterogeneous weighted opponents (`pokelab sprt-sim`, 1,000 runs each):

| δ1 | false-positive rate | power at δ1 | pairs under H0 | pairs under H1 |
|---:|---:|---:|---:|---:|
| 3 pts | 0.8 % | 23 % | 1,065 | 1,345 |
| 5 pts | 2.9 % | 75 % | 573 | 809 |
| 8 pts | 5.0 % | 86 % | 252 | 347 |

The test suite asserts FPR ≤ α on 3,000 simulated runs each for δ1 = 5 and 8 points. **Practical consequence:** proving a single 5-point improvement costs about 1,600 battles. At the scripted tier that is minutes; at Metamon's measured 125 battles/h on the 2-core dev box it is hours. Phase 3's multi-fidelity design exists for exactly this reason. The challenge only uses battles played *after* the candidate was selected, so the screening data that picked it (winner's curse) cannot leak into the test, and the incumbent is re-measured in every challenge.

## D18. Screening = top-two Thompson sampling on the chosen objective (Phase 2)

Each candidate × opponent gets a Beta(1+wins, 1+losses) posterior. A posterior draw of a candidate's objective is the field-weighted mean, mean − λ·(mean − CVaR_α) (default λ = 0.5, α = 10 %, per the master prompt), or the worst case. Top-two Thompson allocates battles between the current leader and a resampled challenger. A slot's screening ends when one neighbour is P ≥ 0.8 best or the slot's battle budget runs out. If P(best neighbour beats incumbent) falls below 0.15, the slot is skipped without a challenge. With a CVaR objective, an SPRT pass must also show P(candidate's objective > incumbent's) ≥ 0.5 on the fresh challenge battles. The SPRT itself tests the mean.

## D19. Sessions are state machines whose state is SQLite rows (Phase 2)

A session (`optimize`, `confirm`, `ablate`) stores its mode state as JSON plus the pickled-to-JSON `random.Random` state. Planned jobs are written in the same transaction as the state that planned them. Counts and posteriors are always recomputed from `battles` rows tagged with `job_id`, never cached. Decisions happen only between jobs, so a resumed session makes the same decisions an uninterrupted one would. `tests/test_phase2.py` runs one 40-battle session and one 20 + 20 split session with the same seed and deterministic fake outcomes, and asserts identical decisions and job plans. On resume, jobs left "running" by a killed process get their finished battles recovered from Showdown's logs via `seat_map` (`recover_orphans`). `scripts/killtest.py` SIGKILLs a real training run's whole process group and audits the result: 258 battles, 258 server-logged, 0 lost, 0 duplicated, 0 jobs over target (repeated twice). A session also stores its field id, usage month, Showdown commit and full config. On resume, `drift()` reports a newer field or a changed Showdown, and `--remeasure` starts a new epoch whose posteriors ignore older battles.

## D20. Confirmation and ablation are sessions too (Phase 2)

`confirm <optimize-session>` plays the champion and the original on the **hold-out** split, paired by opponent (default 20 battles each per hold-out team). It reports the field-weighted delta with a 95 % CI from those fresh battles only. That number, not the optimizer's own search estimate, is the one to believe. `ablate` replaces each slot in turn with one fixed filler and measures paired value per slot. The default filler is the median-usage top-60 species not on the team with its most common set ("replacement level"); `--filler dead` uses Magikarp (Splash), which is closer to a 5-vs-6. Per-slot values are causal for that filler, unlike the associational per-mon telemetry.

## D21. One sqlite connection per thread (Phase 2)

A connection shared by the session's main thread and its job threads raised "database is locked" mid-transaction. The runner's progress reads were also unlocked on a shared connection, and that is the likely cause of the intermittent `int() ... NoneType` shard failure seen in Phase 1. Job threads now open their own connection, and shared-connection reads happen under the runner's lock.
