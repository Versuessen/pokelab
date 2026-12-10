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

## D22. Constraints are a small YAML DSL, checked in plain words (Phase 3)

`config/constraints/*.yaml` holds the following keys, all optional:
- `format`
- `must_include`
- `banned` (a base species bans its formes)
- `banned_items` and `banned_moves`
- `archetype` (one or a list)
- `roles` with `">=1"`-style counts over the role tagger's tags
- `max_low_usage {threshold, count}`
- `tera {allowed}`
- `lock {Species: {field: value}}`

A lock implies inclusion, and generators, mutations and the optimizer never touch a locked field. `Constraints.check()` returns human-readable violations such as "role hazard_setter: have 0, need >=1", never a bare boolean. `pokelab check-team --team F --constraints C` prints legality, per-mon roles and violations. Unknown role names fail at load time, not silently at the end of a 2-hour run. Generated teams are *repaired* toward the constraints: greedy mutations are accepted when they reduce the number of violations. Drawing until a team happens to fit wastes most draws on narrow constraints. The rain example needed 11 draws for 6 legal, satisfying teams.

## D23. The pre-filter is a filter, and its trustworthiness is measured (Phase 3)

Before a generated team costs a battle, `prefilter.py` scores it:
- `@smogon/calc` damage matrices against the 20 most-used species (each with its modal set), in a persistent Node process. Champions Stat Points are converted to EVs (first SP = 4 EVs, then 8), at level 50.
- **answers**: the usage share of threats that some team member outspeeds and OHKOs, walls and 2HKOs, or trades 3HKOs with.
- **threatened**: the share of threats that outspeed and OHKO four or more members.
- **cohesion**: the mean log-lift of usage teammate conditionals.
- **role coverage**.
- total = 0.55·answers + 0.25·σ(2·cohesion) + 0.20·roles − 0.25·threatened.

Offspring below the population's 40th percentile on this score are discarded unplayed. The pre-filter never *evaluates* a team: rankings and CIs come from battles only. The Spearman correlation between pre-filter score and cheap-tier results is computed every generation with a 90 % bootstrap CI and shown in `status`. Without `@smogon/calc` (an old install that never ran `npm install` in `pokelab/js`), the pre-filter falls back to cohesion + roles and logs a warning. The generators keep working.

## D24. Mutations are usage-plausible and legality-checked (Phase 3)

`mutate.py` operators, weighted 3 : 4 : 1 : 2:
- **species swap**: the replacement is drawn from teammate conditionals of the other five.
- **set component**: item, Tera, spread or one move, drawn from the species' usage distribution.
- **speed retune**: the smallest Speed EV investment that outspeeds a benchmark taken from the top-30 modal sets, excluding the mon's own species. Skipped in Champions, where Stat Points work differently.
- **crossover**: the most cohesive core of a donor team replaces the two least-fitting non-required mons.

Every result goes through Showdown's validator and then constraint repair; illegal results are dropped and counted. Measured: 39 of 40 raw mutations of a synthesized team were legal before repair.

## D25. Generation = MAP-Elites with multi-fidelity tiers and a held-back final (Phase 3)

`train --mode build` (constraints) and `--mode novel` (exploration) are resumable sessions like optimize.
- **Niches**: archetype × speed profile (fast / mixed / slow by count of base-100+ or Scarf mons) × hazard stance (stack / removal / rocks / none). The archive keeps the best team per niche, so the output is several *different* good teams, not six variants of one.
- **Tier t1**: each new team plays a few battles against opponents drawn by field weight.
- **Tier t2**: the top 25 % by t1, plus one random lower-ranked team per generation as an *audit promotion*, get more battles. Without the audit, the t1-vs-t2 correlation would be computed only on teams t1 already liked (range restriction), and would look worse than it is.
- **Final tier**: when 70 % of the budget is used, the best distinct elites (at least 2 different species from each other) get fresh battles. The reported win rates and CIs come only from those battles, so the selection that picked a team cannot inflate its numbers.

Each tier can use a different engine pair (`optimize.session.tiers.t1.my_engine` …), e.g. scripted for t1 and Metamon for t2/final. `session_jobs` stores per-job engines, so this survives a resume.

**Fidelity is measured, not assumed.** Spearman ρ(t1, t2) on independent battles of the same teams comes with a bootstrap CI. If ρ falls below `trust_min_rho` = 0.3, promotion doubles: the cheap tier is trusted less and more of the budget goes to t2. Erring toward t2 is the cautious direction.

`novel` uses a hotter synthesizer (temperature 1.4, species down to 0.3 % usage) and favours parents from archetypes the ladder plays rarely. For each team it reports **ladder-expectedness**, the geometric mean of its species' usage: low means opponents will rarely have prepared for it.

## D26. Optimize: blame decides the order, species swaps are capped (Phase 3)

After the incumbent is measured, and again at each new sweep, slots are visited most-blamed first. Blame comes from the session's own per-mon telemetry:

blame = 0.5·(how early it falls in losses) + (damage taken − dealt)/200 − 0.3·KOs per battle + 0.2·(share of battles it never came in)

Faint *order* is used because nearly every mon faints in a loss, so the plain faint rate barely discriminates. Every slot is still visited, so wrong blame costs time, never correctness. Validation: weakening the sample team's Kyurem (Choice Specs → Lagging Tail) moved its blame from −0.22 to +0.35, from 5th to 2nd in visit order.

Species swaps join the slot's neighbours. Candidates are scored by the change in cohesion with the other five plus 2 × how well they check the opposing species that KO'd us in lost battles (Smogon Checks & Counters, conservative p − 4d). At most `max_species_swaps` = 2 swaps are accepted per session (§10 default). Locked and required species are never swapped.

The screening budget now scales with the number of neighbours (max(160, 16 per neighbour)). When it runs out, a challenge starts only if P(best > incumbent) ≥ 0.5. Previously a neighbour at P = 0.41 could start a full SPRT that it was more likely to lose than win.

## D27. Lazily built helpers must not draw from the session RNG (Phase 3)

The split-vs-single equivalence test caught this bug. The optimizer built its Synthesizer lazily, seeded with `session.rng.randrange()`. A resumed session constructs a new Mode, builds the helper again and consumes one extra draw, so its later decisions diverged. Helpers are now seeded from `sha256(session_id)`. The session RNG is used only for decisions, and its state is checkpointed. A generator variant of the test interrupts a 50-battle build session at 24 battles (same total budget), resumes it, and asserts the identical job plan and the identical final teams.

## D28. Posteriors pool across opponents; flat per-opponent priors were biased (Phase 3)

The recovery acceptance run (D26) found this bug, which dates from Phase 2. Screening drew each candidate's objective from an independent Beta(1,1) per field opponent. With ~40 opponents and 10–30 screening battles per candidate, most matchups are unseen and sit at 50 %. The incumbent has ~2 battles per opponent from its initial measurement and sits near its true rate. Every lightly measured challenger was therefore pulled toward 50 %.

In the run, the weakened team's Kyurem slot had a species swap at 23/28 wins and the restored Choice Specs at 7/10, against an incumbent at 59/92. Screening still reported P(best > incumbent) = 0.43. All six slots were pruned, nothing was challenged in 1,340 battles, and the recovery test FAILED. Generation's `fitness()` had the same flaw, which compressed cheap-tier scores toward 50 % and weakened rank correlations.

Now:
- A posterior draw samples the team's *overall* rate p ~ Beta(1 + W, 1 + L) from its pooled record.
- Each matchup is plugged in at its conditional mean (m·p + wᵢ)/(m + nᵢ), with m = 8 pseudo-battles. An unseen matchup inherits the team's own level.
- Plugging in means rather than drawing per-matchup noise keeps the CVaR term from penalising a team merely for having few battles.

A regression test asserts P(28-battle 82 % challenger > 92-battle 64 % incumbent) > 0.85 under both the mean and the mean-CVaR objectives, and ≈ ½ for an equal-strength challenger. The SPRT acceptance test was never affected: it uses only discordant pairs on fresh battles.

## D29. A seat is a policy string, stored with every battle (Phase 4)

`engine[:agent][@key=value,…]`, e.g. `scripted`, `scripted:heuristic_stock`, `foulplay@search_time_ms=500`, `metamon:Abra`, `metamon:Kakuna@temperature=0.8`.
- Keys override `engines.<engine>.<key>` for that seat only (`Seat.opt`).
- The canonical string sorts its keys, and it is what `seat_map`, `session_jobs` and `battles.my_engine/opp_engine` store, so every battle records exactly who played it.
- Unknown engines and malformed parameters fail at parse time.
- Capabilities resolve per policy: an exact probe of `metamon:Abra` wins; otherwise the engine-level probe of `metamon` applies.

## D30. Opponent pools are named, versioned, hashed, and their weights are labelled as modelled (Phase 4)

`config/pools/<name>.yaml` lists members (policy, weight, documented strength, source note).
- A pool's identity is `name@vVERSION#hash` (hash over the normalised members). Humanize sessions store the whole pool; tier draws (`@pool`) store it under `pools_used`. A result can always be traced to the exact mix.
- Weights are renormalised. The file says `weights_basis: modelled`, and every report prints the weights next to the numbers that depend on them. They are a guess at a rating band, not a ladder measurement.

Shipped pools:
- `ladder-1500`: 20 % scripted, 25 % SmallRLGen9Beta, 40 % Abra, 15 % Kakuna.
- `ladder-1800`: 15 % SmallRLGen9Beta, 30 % Abra, 40 % Kakuna, 15 % foul-play.
- `stress-test`: Kakuna and foul-play, 50/50.

Strength sources are the installed Metamon docstrings: Abra ≈ 50 % and Kakuna ≈ 71 % GXE in gen9ou against humans with sample teams. Kadabra3 (~64 % per the master prompt's notes, not in the installed docstring) plays fine here (6/6 vs scripted) but is left out until its strength is sourced.

**Humanlike members must sample** (§4.3), and the loader refuses violations:
- Metamon evaluates with sampling by default (amago `sample_actions_val=True`; verified in the installed source). Only its ensembles (`KakunaEnsemble`, `TaurosEnsemble`) force argmax (`ensemble.py` sets `sample_actions_val=False`), so they are rejected as humanlike members.
- Also rejected: temperature < 0.3 and `team_preview_argmax`.
- A member can be marked `humanlike: false` (the scripted bot, foul-play) and is then exempt.

The imitation-learned models (SmallIL/MediumIL/LargeIL) are the paper's Gen 1–4 policies (`MinimalActionSpace`, poke-env backend). They are **not probed in gen9ou** and not used. The humanlike core is SmallRLGen9Beta (offline RL purely on human Gen 9 replays) plus Abra.

## D31. Humanlike and ceiling seats (Phase 4)

`evaluation.humanlike` (default `metamon:Abra`) pilots my seat "at roughly my skill". Its ~50 % GXE against humans makes it a median ladder player, matching the §10 default band (1500–1800, mid-ladder).

`evaluation.ceiling` (default `metamon:Kakuna`) is the strongest model available locally. foul-play is an alternative ceiling (`--ceiling foulplay`), but it searches rather than imitates and has no published GXE.

Both are configurable per run (`--humanlike`, `--ceiling`). The humanlike seat goes through the same must-sample check as pool members.

## D32. Humanize = paired humanlike vs ceiling arms on the hold-out field (Phase 4)

`pokelab humanize <session> | --team a.txt,b.txt [--pool …] --budget 3h`.
- **Teams:** a build/novel session's finalists, or an optimize session's original and champion.
- **Draws:** each draw is one opponent *team*, taken from the **hold-out** split by field weight (the search never saw these teams), and one opponent *policy*, from the pool by weight. It is played by both arms with the same k battles, and the two jobs share a `pair_group`.
- **Gap:** ceiling − humanlike is a paired mean over draws, so opponent luck cancels.
- **Allocation:** round-robin over teams, so every team has the same number of draws whenever the session stops.

Statistics:
- Wilson 95 % for each arm's win rate. Because draws are sampled proportionally to field × pool weight, the plain proportion is the weighted estimate.
- Student-t 95 % for the gap. The per-draw SD is floored at 0.5: with two identical draws the sample SD is 0, and the first smoke run printed a gap of "+50 [+50, +50]" from 2 draws.
- No CI and no verdict below 10 paired draws.
- Verdict: *forgiving* if the whole gap CI is below 5 pts; *needs precise play* if it is entirely above 5 pts; otherwise *unclear*. The humanlike number is the one to choose teams by.

`pokelab report <session>` writes Markdown and HTML with the pool table, both arms, the gap, the verdict, and humanlike win rate per opponent policy.

## D33. Memory decides concurrency when Metamon is on both seats (Phase 4)

Each Metamon seat is a process holding a model; peak RSS was measured with `calibrate`: Abra 1.7 GB, SmallRLGen9Beta 1.4 GB, Kadabra3 1.6 GB.

Before each batch, the session caps workers at (MemAvailable − 700 MB) / (Metamon seats per battle × `evaluation.metamon_seat_mb`, default 1900). On the 8 GB sandbox, two Metamon seats per battle means 1 worker; two workers would have meant an OOM kill. On a 16 GB machine the same rule allows 2–3.

Sessions also check every policy a batch needs (`engine_available`, cached per engine) and stop with a message naming the missing engine and the resume command. Humanize checks every pool member and both seats before creating the session.

## D34. Metamon `pokeagent` backend: patched in our launcher, not upstream (Phase 4)

`metamon/env/wrappers.py` (commit 0a00a75) selects `PokeAgentPlayer` for `battle_backend="pokeagent"` but never imports it. Every agent on that backend (Abra, Kadabra*, SmallRLGen9Beta, Minikazam) died with `NameError` before its first battle; Kakuna uses the `metamon` backend, which is why Phase 0 never hit this.

`engine_shims/metamon_launch.py` injects the class into the module before evaluation and logs that it did. The upstream checkout stays untouched, so updating Metamon can't silently undo the fix, and once upstream fixes it the patch becomes a no-op. Measured afterwards against scripted, 6 battles each:

| agent | won | battles/h | peak RSS |
|---|---|---|---|
| Abra | 6/6 | 236 | 1.7 GB |
| SmallRLGen9Beta | 5/6 | 357 | 1.4 GB |
| Kadabra3 | 6/6 | 312 | 1.6 GB |

## D35. Search tiers can name the evaluation seats symbolically (Phase 4)

In `optimize.session.tiers`, `my_engine` / `opp_engine` accept `@humanlike`, `@ceiling`, `@pool` (= `evaluation.pool`) and `@pool:NAME`. For example, t1 can stay scripted vs scripted (cheap), while t2 and final use `{my_engine: "@humanlike", opp_engine: "@pool"}`. This is the §6.6 "screen cheap, promote survivors to humanlike pools" chain. Symbols are resolved at plan time with the session RNG and stored on each job as concrete policy strings, so a resumed session replays the same draws.

## D36. The game plan is built from logged battles, and says which pilots played them (Phase 5)

`pokelab plan [--team F] [--pilot auto|humanlike|all|POLICY] [--q 0.10]` parses each battle of the team once from the server logs into `strategy_features`: leads, faint turns per mon, Tera (mon, turn, type), opponent six, opponent archetype (from the field the opponent came from), pilot and opponent policy.

`auto` uses only humanlike-pilot battles once there are ≥ 400 of them, and otherwise all pilots. The plan's first line names the pilot mix either way. `pokelab plan collect --budget 2h` plays the team with the humanlike pilot against the pool across the whole field, to build that dataset.

The lead assignment is reported: the scripted pilot picks leads uniformly at random (measured: ~1/6 each over 2,486 battles). Lead comparisons from those battles are therefore close to a randomized experiment, while chosen leads (Metamon) are observational.

## D37. Rules: one family, Benjamini–Hochberg, and "alive" compared at equal material (Phase 5)

Families:
- lead (led with X);
- Tera (on X, by turn 5, none at all);
- first-to-faint (X fell first);
- alive (X alive at turns 5, 10, 15, 20).

Each is tested in scopes: all battles, vs teams containing each of the top-25 threats, and vs each archetype. A scope that equals all battles is skipped. Each arm needs ≥ 15 battles.

Statistics:
- Two-sided Fisher exact p, and a Newcombe 95 % CI on the difference. Both are verified: Fisher against exact rational arithmetic, Newcombe against the textbook example.
- **All rules tested for a team form one family**, and Benjamini–Hochberg at q = 0.10 decides what survives. Only survivors appear, each with both arms' n, the CI and q.

**Alive rules are stratified by (my mons down, their mons down) at that turn.** They use the Mantel–Haenszel risk difference (Sato variance) and the Cochran–Mantel–Haenszel test, so "X alive" is compared with "a different mon down, same score". Simulation with confounded strata: the estimate is unbiased (0.101 for a true 0.10), the CI covers 96 % of the time, and the null false-positive rate is 4.75 %.

The first version stratified by the *difference* (mine − theirs). The null-data test caught it: on synthetic battles with no real effects it produced ~35 'alive' discoveries per dataset, because "X down" always means fewer of my mons left and 5-v-4 is not 2-v-1. With both counts held fixed, 10 null datasets give at most 1–2 stray discoveries in total, within q.

On the sample team (2,604 battles, 1,251 tests, 137 survivors) this gives:
- **preserve** Zapdos, Kingambit and Kyurem (+7 to +11 pts at equal material);
- **fine to trade early** Slowking-Galar (−17 pts if still alive at turn 5) and Cinderace (−8 pts). Battles where they were still in at equal material went worse, so they do their job early.

## D38. Team preview: the best lead is flagged only if it beats the others after FDR (Phase 5)

For each of the top-25 threats and each archetype, the table shows:
- the lead with the highest win rate, shrunk toward the matchup average (+10 pseudo-battles);
- that lead's Wilson CI and n;
- a ✓ only if the corresponding lead rule survives FDR;
- *keep healthy* (that scope's strongest equal-material alive rule).

A recommendation needs ≥ 3 leads with ≥ 10 battles each, because best-of-six flatters the winner. In 6v6 singles all six are brought, so the "back line" is the rest of the team, ordered by who to keep healthy.

## D39. Cheat sheet: calcs rank the answers, the logs are shown next to them (Phase 5)

`@smogon/calc` gained a `duel` op: for each (my mon, threat) pair, the best move each way with its min/max % and the calculator's own description string, using the threat's most common set.

Answers are scored: outspeeds and OHKOs > survives a hit and OHKOs > 2HKO combinations > walls it.
- **Delayed moves (Future Sight, Doom Desire) don't count.** With them, Slowking-Galar scored as a good Zamazenta answer while the logs said it was KO'd by Zamazenta 357 times and KO'd it 89 times.
- When the logs contradict a calc answer by more than 2:1 (≥ 20 battles), the answer is demoted and marked "but logs: …".
- Scarf speed is shown whenever Choice Scarf is ≥ 15 % of a threat's items.

The one-page cheat sheet (A4 print CSS, verified 1 page with headless Chrome) carries leads, the top-2 answers per threat and the two strongest rules per family.

## D40. `plan --vs` is a file lookup that cannot touch a battle (Phase 5)

The router sends `plan --vs` straight to `strategy/vs.py`, which imports only the standard library (it keeps its own copy of the export normaliser, pinned by a test, to avoid `teams.py`'s `urllib` import). It reads `data/plans/<team>.json`.

That file is precomputed by `plan`: compact battle records, likely-set digests for the top 150 species, and calc answers for the top 80 threats. The lookup reports:
- leads in battles vs similar teams (each battle weighted by species overlap with the six; ≥ 3 shared if that leaves ≥ 40 battles; effective n);
- likely sets with probabilities;
- answers with calcs and logged KO counts;
- the speed order, including Scarf;
- the FDR-surviving rules for those threats.

Measured: 0.05–0.07 s wall-clock including interpreter start. A test asserts < 2 s and that no socket, HTTP, urllib, websockets or poke-env module is loaded.

## D41. Replay review: finished games only; engine disagreement from Metamon's own replay parser (Phase 5)

`pokelab review <replay URL | .json | server log | .html> [--player NAME] [--no-engine]`.
- **What it accepts:** URLs only from `replay.pokemonshowdown.com`, and only logs that contain `|win|` or `|tie|`. Live battle links and unfinished logs are refused with a message. Your side comes from `--player` or from team overlap with the plan.
- **Plan check:** lead vs the plan's best lead for that opponent six (a small deviation if the intervals overlap), Tera choices that hit a negative rule, mons lost before the turn the plan says to keep them, and a first faint with a negative rule.
- **Engine pass:** `engine_shims/metamon_review.py` runs in Metamon's venv, separate process. Metamon's replay parser reconstructs your first-person view (team predictor for hidden sets), exactly as for its training data. The ceiling agent (Kakuna) then reads the whole trajectory once. For each decision it reports the probability of your move, its own top move, and the critic's advantage A(s, your move) via amago's `get_values`. The five turns with the most negative advantage are listed.
- **Alignment check:** Kakuna picks Abra's move in 54 % of decisions (median probability 0.56), far above chance. A misaligned action mapping would sit near 10 %.
- **Reproducibility:** the team predictor samples hidden sets, so seeds plus `PYTHONHASHSEED=0` make reviews reproducible (two runs gave identical output).
- **Turn labels:** Metamon numbers a decision by the state before it, so displayed turns are +1, and replacements are labelled as such.

## D42. The desktop app is a shell around the same lab engine, not a rewrite (Phase 6)

The master prompt asked for a web UI; the app delivers the same screens as an installable program, built like Hapax: Tauri 2 (Rust shell, React UI, Hapax's design system).
- **The engine stays Python.** poke-env, the engines' own virtualenvs, the statistics and every test already live there. The app runs `pokelab.py api`, a standard-library HTTP server whose task runner launches the same `pokelab.py` commands the CLI uses. CLI and app results are therefore produced by identical code, and the WSL and Linux install paths keep working unchanged.
- **Tasks are whitelisted.** `api.build_argv` maps ten task kinds (train, resume, confirm, humanize, ablate, plan, collect, review, component, build-field, calibrate) to argument lists. Paths must resolve inside the PokeLab folder (team writes inside `teams/`, constraint writes inside `config/constraints/`). There is no generic command route. A test asserts that no kind produces a ladder, login or challenge argument.
- **Review takes only finished public replays or saved files.** Any other URL is refused at the API, before the review's own check (D41).

## D43. The window never talks to the network (Phase 6)

The lab engine binds 127.0.0.1 on a port chosen by the OS. It requires a bearer token that is generated for each launch, and a watchdog exits it when the app's process dies.
- The webview never opens a connection, not even to 127.0.0.1. Every request goes through the Rust command `api_request`, which adds the token and forwards it with `ureq`. This keeps the CSP strict (`connect-src 'self' ipc: http://ipc.localhost`) and avoids WebKitGTK's mixed-content and origin quirks with the `tauri://` scheme on Linux.
- CORS headers are only sent for the app's own origins and the Vite dev server (tested).
- Reports render in a sandboxed `srcdoc` iframe from text fetched through the same command.

## D44. Python comes from a bundled `uv`, into the user's data folder (Phase 6)

Freezing the engine (PyInstaller and similar) was rejected: foul-play and Metamon need their own virtualenvs, poke-env and websockets load lazily, and every update would ship a new 100 MB+ binary. Instead:
- **Bundled `uv`.** The app bundles the pinned `uv` (0.11.32) as a sidecar named `pokelab-uv`, so it can't collide with a distro `uv` in `/usr/bin`.
- **First start.** `uv python install 3.12` and `uv venv --seed` set up Python in the data folder (`~/.local/share/PokeLab`, `%LOCALAPPDATA%\PokeLab`), then the backend's three requirements are installed. This takes about a minute once and is skipped while `requirements.txt` is unchanged (a stamp file). `--seed` provides pip, which the engine installer needs.
- **Updates.** The bundled engine copy is synced when its VERSION changes:
  - program files (`pokelab/`, `pokelab.py`, `setup/`, `scripts/`, `docs/`, `config/default.yaml`) are replaced;
  - stale `.py` files are pruned;
  - user-editable seeds (`teams/`, `config/pools`, `config/constraints`) are only copied when missing;
  - `config/current.yaml`, `data/`, `reports/` and `external/` are never touched. Rust tests cover the keep/replace/prune rules.
- The engine installers get the bundled `uv` through `POKELAB_UV`. foul-play's venv falls back to `uv venv` when `python3 -m venv` is unavailable (Debian/Ubuntu without `python3-venv`).

## D45. Components: pinned, verified, the same code for app and CLI (Phase 6)

`pokelab components [install NAME] [--json]` and the Setup page share `pokelab/components.py`:
- **Node.js.** A system Node ≥ 20 is used if present. Otherwise portable Node 22.11.0 is downloaded and checked against the SHA-256 in nodejs.org's `SHASUMS256.txt`. npm always runs as `node npm-cli.js` next to that node, with no shell and no PATH lookup.
- **Showdown.** Pinned to commit `fa76963dc18f`, fetched with a shallow `git fetch` of that commit, or as a tarball when git is missing (typical on Windows). The commit is recorded in `.pokelab-commit` so provenance (`showdown.commit`) stays exact without `.git`.
- **foul-play and Metamon.** These run the existing `setup/install-engines.sh`, so CLI and app installs are identical. They are not offered in the Windows app (native builds are untested there), and the Setup page points to the WSL install. foul-play remains a separate process under its own GPL-3.0 license.

## D46. Live view: progress, best-so-far, where the battles went, what more time buys (Phase 6)

- **Best-so-far.** Shown with the same weighted estimate and interval as `status`. While a build/novel search runs, its archive is marked selection-biased; the final fresh-battle round replaces those numbers.
- **Heat map.** Battles per candidate × opponent (top 12 × 24 by count). It shows where the sequential tests spent the budget.
- **Value of more time.** Uses the measured rate (last 300 battles) and the leader's current interval: half-width × √(n / (n + 0.3·rate·minutes)), for 15/30/60/120 minutes. The 0.3 share is an assumption that is displayed, not hidden. The estimate covers only how much the interval narrows, not how much the win rate would move.
- **Stale sessions.** A session marked running whose last update is more than 15 minutes old is shown as *stale* (the app or computer stopped mid-run), and Resume continues it.

## D47. Releases: one per push, signed updates, safe without secrets (Phase 6)

The workflow is Hapax's:
- **Version.** `<major>.<minor>.<run number>`.
- **Targets.** Linux builds on Ubuntu 22.04 (deb, rpm, AppImage); Windows builds NSIS (per-user, no admin).
- **Updates.** Releases are signed with the updater key. `latest.json` keys per bundle type, so an rpm install updates from the rpm.
- **Release notes.** Plain-text `release-notes.md`.

Differences from Hapax:
- **Python tests run in CI.** Showdown is installed first by `components install showdown`, which also tests the installer on every push.
- **Missing secrets don't fail the run.** It builds unsigned installers as run artifacts and skips publishing with a warning, instead of failing.

## D48. One task for end users; the lab stays underneath (v2.1)

The app's first screen is a 3-step training: format, team, start. Everything the lab can do remains (expert tools, CLI), but nothing in the main flow asks for engine names, budgets in battles, constraints files or statistics settings.
- **Defaults instead of questions:** the current meta as opponents, "until it's done" as the time (capped at 12 h), `subproc` bots on most cores.
- **Persistence:** the wizard's draft (format, team, locks, opponents, time) lives in local storage, so moving between Library, My teams and Train never loses it.

## D49. Zero setup: the backend installs itself; Showdown follows its latest version (v2.1)

`bootstrap.start()` runs when the API starts: Node (system ≥ 20, else portable + SHA-256), Showdown, calc, icons, format list. Each step is idempotent, and the icon step can't block (offline, the app shows names).

Showdown is no longer frozen at a tested commit in the app. New formats (a new Champions regulation) must appear without an app release. A newer build is fetched and built into `pokemon-showdown.next` in the background and switched in by rename at the next start, before the server runs. A running training never sees files change, and a failed build leaves the current one untouched. Reproducibility is kept by provenance: every session records the commit, `drift()` reports a change, and `resume --remeasure` re-measures. The CLI still installs the tested commit by default.

## D50. Auto-train = OptimizeMode per route + routes + a hold-out final (v2.1)

The paired-SPRT coordinate descent (D-Phase 2) is reused unchanged per route; AutoMode adds:
- **Fill.** Complete any partial input from usage stats, or from library usage for new formats, or from rules (STAB/coverage move scoring, role spreads in the format's stat system, sensible items). The validator repairs the result.
- **Neighbourhoods.** Every slot not set-locked gets three kinds of candidates:
  - usage neighbours (as before);
  - species swaps (unlimited, never for locked species);
  - an exploration window over abilities, the whole legal move pool (score-ranked), an item pool plus the species' Mega Stone, role spreads and nature flips, IV tweaks (not in Champions: IVs are fixed at 31), and Tera.

  The window rotates with sweep and route, so later sweeps test what earlier ones did not. Screening stays top-two Thompson.
- **Routes.** At a local optimum (a sweep without an accepted change), a new start is built: "rebuild" keeps the locks plus half of the champion, "fresh" keeps only the locks. It is climbed, then a paired SPRT duel decides whether it replaces the champion. Training stops after `routes_without_gain` = 2 failed routes in a row (or `max_routes` = 4).
- **Final.** The champion, and the user's own team when it was complete, are played on the hold-out quarter of the field; only these numbers are the result. A time limit at 85% of the budget jumps to the final (with headroom for it) and the result says it stopped by time.

The stopping statement is deliberately modest: "no tested change won ≥ δ more (δ = SPRT δ₁ = 5 points) and N rebuilt teams ended worse". A search space of ~10^90 can't be exhausted; claiming "the maximum" would break the honest-statistics rule.

## D51. Format knowledge comes from the simulator (v2.1)

`teams_tool.js` answers everything per format from the rule table:
- **Sizes and levels:** min/max team size, picked size, adjust level, EV limit.
- **Stat system:** Champions uses Stat Points with a maximum of 32 per stat and 66 in total, stored in the EV fields.
- **Mechanics and clauses:** Tera and the item clause.
- **Legality:** legal species (`checkSpecies`), items (`checkItem`), banned abilities, move pools (`getMovePool` + `checkMove`).
- **Stats:** computed with the mod's own `statModify`, so Champions' level-50 formula is exact. Garchomp checks out as 358/359/333 in OU and 169 Spe in Champions.

Nothing about a format is hard-coded in PokeLab, so a new regulation works as soon as Showdown has it. The "current regulation" badge is the newest "Reg X-Y" tag present (today: M-D).

## D52. The team library: public replays, honestly labelled (v2.1)

There is no public list of every team played on Showdown. The library uses what is public: the replay search API and replay logs (saved replays only; private and password-protected ones are skipped), plus pkmn sample teams.
- **Team identity:** the six species at team preview, with formes resolved from switch-ins.
- **Per-team observations:**
  - moves, excluding moves called by another move and Struggle;
  - items: `-item` except Trick-style transfers, `-enditem`, `[from] item:` with `[of]` attribution, and Mega Stones;
  - abilities, excluding those revealed after Mega Evolution;
  - Tera types;
  - complete sets from `|showteam|`.
- **Crawling:** newest first, stopping at known replays, then backfilling to 400 replays per format; one request at a time with a pause.
- **Usage for new formats:** the same data gives a `UsageStats`-shaped model (`library_usage`), weighted by appearances, for formats Smogon has no monthly statistics for yet (Champions Reg M-D started on Dec 2). The optimizer, the opponent field and game plans use it.
- **Labelling in the UI:** what is revealed vs filled in, where the data comes from, and that coverage is limited to public replays.

## D53. Bots choose at team preview from the matchup (v2.1)

`GimmickHeuristicsPlayer.teampreview` scores each Pokémon against the six it sees: the best effectiveness of its own attacks (with STAB), minus the worst effectiveness of the opponent's types against it, plus a speed edge. It brings the best ones (pick formats) and leads with the best. With poke-env's random default, BSS training measured random three-Pokémon subsets, and leads everywhere were noise. Consequence: lead rules in game plans are no longer randomized comparisons and are labelled observational.

## D54. Icons: Showdown's sprites, fetched to the user's machine (v2.1)

The menu sprite sheet (40×30 cells, 12 columns), the item sheet (24×24, 16 columns) and the client's `BattlePokemonIconIndexes` are downloaded from play.pokemonshowdown.com into `data/icons/` at first start and refreshed monthly. They are not stored in the repository or the installer. Icon numbers follow the client's rule (dex number ≤ 1025, else the forme table), so new formes and Megas get their icons as soon as Showdown's client has them. The webview reads the files through Tauri's asset protocol, scoped to that folder, so the no-network rule for the window (D43) holds.

## D55. Doubles: one brain that scores both slots' legal actions as a pair (v2.2)

poke-env's stock doubles play runs the singles heuristic once per (active, opponent) pair and ignores everything that makes doubles different. Writing a doubles brain on poke-env's `valid_orders` (every legal single order per slot, targets and gimmick variants included) keeps it exactly legal by construction.
- **Pair evaluation:** score the pair, not the slots. Damage on the same foe is summed before capping at its HP (focus fire is rewarded, overkill isn't), the knock-out bonus scales with the foe's threat, and partner damage from spread moves counts unless the partner protects.
- **Pruning:** the 14 best actions per slot (by solo value) are crossed, so at most 196 pairs are scored per turn.
- **Where it lives:** in the same `GimmickHeuristicsPlayer` the singles bots use, so in-process and multi-process seats, team preview and gimmick counters are shared.
- **Acceptance bar:** "equal strength" is measured against the same baselines and procedure as the singles bot (mirrored teams, stock heuristic and max-power opponents). The bars are 67/84% vs 64/83% at 0.06 vs 0.05 s per battle.

foul-play and Metamon are singles engines; for doubles, auto-train uses the heuristic seats and `capabilities` warns when an expert config asks otherwise.

## D56. Training settings: levels the user can read, parameters the engine needs (v2.2)

The settings are levels 0–10 defined once (`autotrain.SETTINGS`), with a title, an explanation, and what more or less does. `settings_params` maps them to optimizer parameters. Defaults are calibrated so the default levels give exactly the v2.1 parameters (δ₁ = 0.05, α = 0.05, 1500 pairs, 2 failed routes, mean objective, field weights ∝ appearances).
- **Rewards change the score of a battle:** `battle_reward` combines win, margin (Pokémon left vs the opponent's) and speed (turns) into [0, 1]. Changes are still decided by a paired sequential test. With scores, the discordant-pair count becomes a sign test (`pair_counts`: a > b vs b > a, ties dropped), which has the same validity and is identical for 0/1 results.
- **"Popular opponents"** raises field weights to the power α (`meta_alpha`, 0–2).
- **"Hard matchups"** switches to the existing mean − λ·CVaR objective guard, with λ growing with the level.
- **"Keep my Pokémon"** adds a margin (δ₀ > 0) to the test when a change removes one of the user's starting Pokémon.
- **The headline doesn't change:** the final measurement always reports the plain win rate (unpatched `Session.records`) on held-out teams, so rewards shape the search, never the headline.
- **Changing settings mid-training:** the running task is paused after its current battles, the settings are written into the session's stored parameters, and it is resumed. A finished training is reopened from its champion: a new route starts with `routes_without_gain` = 0 and the old result removed.

## D57. Tournament team sheets as a library source (v2.2)

For VGC formats, Limitless' public API lists online tournaments with every player's open team sheet (species, item, ability, moves, nature) and record. A tournament belongs to a Showdown format when its format code or its (NFKC-normalised) name carries the same regulation tag as the format's name ("Reg M-D"). Matching on the tag rather than a hard-coded list makes the next regulation work without a code change.
- **Limits:** tournaments with ≥ 8 players; 40 per refresh; every 12 h; one request at a time.
- **What's stored:** teams are complete (`sets`); appearances count towards "played" and trends, but not towards replay win rates; results are kept per tournament and player.
- **Smogon:** forum team dumps were considered, but the public crawler behind them is no longer available. Smogon's sample teams (pkmn API) remain.

## D58. Battle telemetry per field position (v2.2)

`telemetry.parse` keyed the active Pokémon by side. In doubles the second active's damage, faints and KOs were attributed to whichever Pokémon had switched in last. Keying by position (`p1a`/`p1b`) fixes doubles and changes nothing for singles: there is one position per side, and the existing tests pass unchanged.

## D59. Icons through the API channel, not the asset protocol (v2.2.x)

The window loaded the icon sheets with Tauri's asset protocol: a file path turned into an `asset://` URL and checked against a glob scope. That depends on the exact path string (Windows mixes `\` and `/`, `%LOCALAPPDATA%` can differ from the canonical path), and when it fails the icons are silently empty boxes. Every other piece of data already reaches the window through `api_request`, so the two sheets (about 0.5 MB) do too: base64 once per start, turned into `blob:` URLs. No file paths, no scope, one CSP entry (`img-src blob:`), and the `protocol-asset` feature is dropped. Downloads are all-or-nothing and retried in the background, so a flaky first start heals itself.

## D60. Errors are shown and logged, never a dark window (v2.2.x)

React unmounts the whole tree on an uncaught render error; in the desktop app that leaves only the dark background. An error boundary per screen (reset when the screen changes) and one around the window keep the sidebar and show the message with Try again / Back to Train / Copy details. The same details, plus uncaught errors and rejected promises, go to `data/logs/ui-errors.log` through the lab engine, because the window has no console the user can see. Screens also tolerate missing fields instead of assuming a complete training record.

## D61. Bring N of 6 is tested after the search, per opponent (v2.3)

In VGC each player brings 4 of 6 and leads with 2, chosen after seeing the opponent. Testing every choice (90 per opponent) inside the search would multiply its cost, and the right choice depends on the final team anyway, so it is a phase of its own after the search: a cheap type-matchup score narrows the 90 to 5, real battles pick between them and the bot's own choice in two rounds, and a choice is only adopted when it beats the bot's own pick clearly (one-sided p < 0.2, deliberately lenient because both are good choices and a false switch costs little). The choice is carried as an engine policy option, so the battle records say exactly which order was played and resumes are exact. The final measurement uses the plan against hold-out teams that resemble a training opponent (all but two Pokémon shared): this keeps the headline honest about how well the choices generalise instead of measuring them on the teams they were tuned on. For a player the plan always names a concrete choice; the bot's own pick is read from the simulator's input log when that did best.

## D62. Regulation watch repairs into a copy (v2.3)

Showdown changes formats without warning; a team that was legal last month can fail at team preview. After each simulator update (and every 6 hours) every saved team and every training's best team is validated, cached by a hash of format and team so unchanged teams cost nothing. Unfinished saved teams are not reported: "must bring 6" is not a rule change. Repair never edits the original: it saves a legal copy with the smallest changes that make it legal (replace banned Pokémon, re-complete sets the validator names) and offers to train it, because "legal" is not "good", and a new training finds the best replacement.

## D63. Smart bots only where they measurably help (v2.4)

"Smart" must mean stronger, so every variant was played against the fast bot with identical teams on both sides. A one-turn lookahead for singles (speed order, knock-outs before the reply, damage taken, switch-ins) won 57.3% of 480 games at the same speed, and ships. Five doubles variants on top of the pair search (who moves first, damage taken, first-strike knock-outs, Protect prediction) scored 45–50% in 160–240 games each, within noise of or below the fast brain, so doubles keep the fast brain and the app says so instead of offering a label without substance. The choice applies to both seats: a team trained against smart opponents but piloted by a fast bot would be measured with a handicap.

## D64. "How human" is a behaviour profile, not move matching (v2.4)

Replays do not contain the information a bot needs to decide (the request with its own options), so asking the bot what it would have done at each human decision would need a reconstruction that is itself a guess. Instead the same counts are taken from both sets of logs: switching, Protect, non-damaging moves, gimmick timing, game length. The similarity is a plain average of per-metric ratios, shown with the table so the gaps (bots switch about half as often as people) are visible.

## D65. VGCPastes over Pikalytics; best-of-3 as the tournament signal (v2.4)

The VGCPastes repository is a public sheet of full PokéPaste teams with player, event and placing; its tab list and CSV export are readable without an account, so it is imported like the tournament lists. Showdown replays carry no tournament marker; unrated best-of-3 games are the closest honest signal (tournament rounds, scrims), so those are tagged and counted twice rather than called "tournament replays".

## D66. Smogon statistics are blended, not preferred (v2.4)

Smogon's monthly statistics cover far more games than public replays but lag behind a new regulation by a month or more; the replay library is current but thin. A per-species mixture with a weight that falls as the month ages keeps both strengths. The 1630 cutoff (upper ladder) was the user's choice.


## D67. Discord status: local IPC, named teams, slow rotation (v2.5)

- **Local only.** Rich presence goes over Discord's own IPC pipe on the same PC, through the Rust shell (`discord-rich-presence`). PokeLab opens no connection; Discord's client fetches the Showdown sprite it is pointed at. Without an application ID the feature is inert, so a build without one behaves exactly as before.
- **On by default, one switch off**, plus "Only the format" for people who do not want to show their team. That mode drops every line that names a Pokémon or another team.
- **Rotation every 15 s, not 3 s.** Discord accepts about 5 activity updates per 20 s and other clients refresh roughly every 15 s; a 3 s rotation would be throttled and look frozen. The elapsed timer is Discord's own and costs no update. The shell sends at most one update per 4 s and always the newest wish.
- **Line set.** Battle count, win rate (after 50 battles), the phase or the Pokémon being polished, the number of opponents, the weakest opponent group and the MVP. "Changes kept" was dropped as meaningless outside the app; detailed numbers (slot n of 6, minutes left) were dropped for charm.
- **Team names are a model, not a lookup.** Roles come from what the set does in the simulator's data (forme after Mega Evolution, move effects, how rare a move or ability is), scored with team context. Meta teams only break near-ties for the key Pokémon (5 of 6 shared, within 2.5 points), so the name follows the team the training is actually building. Names are heuristics, like the role tags in reports.

## D68. Pause by control file, and a warm pause (v2.5)

Windows processes started without a console cannot receive Ctrl+Break, so the app's pause did nothing until a hard kill. Control files work the same everywhere and need no console. A paused training keeps its process (simulator, knowledge, caches) and only stops battling, because a cold resume costs 10 s here and more on slower PCs; after 30 minutes idle the process ends to free memory. Cancelled in-flight battles are not lost: finished battles are recorded and the job stays pending.

## D69. Queue rather than parallel trainings (v2.5)

Two trainings at once halve each other's speed and make battles-per-minute numbers meaningless. A second training waits; a paused training does not hold the queue, since it uses no CPU.

## D70. Show the search's own numbers (v2.5)

The overview shows what the training is deciding with the exact quantities it uses (P(best) from Thompson screening, the SPRT's LLR and bounds), not a simplified score, so "Better" means what the statistics mean. Bounds are labelled with their error rates (α, β) and the gain they look for.

## D71. Names follow the battles (v2.5)

With two Mega Stones only one Mega Evolves per battle; the name should follow the one that does. The battle evidence (Mega forms seen, KOs and damage, how often a Pokémon is brought) only adjusts the model's ranking, and only after 40 battles, so a name does not change on noise. Mega forms are under-counted in the battle records (the forme appears only on later switch-ins), so they are used as a comparison between Megas, never as a rate.

## D72. Export leaves the PC only on request (v2.5)

PokéPaste upload is the one feature that sends a team anywhere, and only when its button is pressed. Pictures and guides are made in the app; PDFs go through the system print dialog ("Save as PDF") instead of a bundled PDF engine.

## D73. Second-PC helper: LAN only, signed, same simulator (v2.5)

A helper is off by default and listens only while switched on. It refuses non-private addresses and unsigned requests; the pairing code is the key (8 characters from 32 symbols, about 40 bits) and brute force is stopped by a 10-attempt block. A helper must run the same simulator commit, otherwise its battles would not be comparable to local ones; its battle logs are recorded through the same parser so statistics and reproducibility are unchanged. It is a convenience for one's own PCs, not a server: no public exposure, no internet relay.
