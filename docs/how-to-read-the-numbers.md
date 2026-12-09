# How to read the numbers

Every number PokeLab shows comes from battles played on your own computer, between bots, on a local Showdown server. This page explains what each kind of number means and how much to trust it.

## Win rates always come with an interval and n

"**62.0% [55–69] n=252**" means: in 252 battles the team won 62.0% of the time, and the 95% interval runs from 55% to 69%. That interval is the range of true win rates that are consistent with what was observed.

- **Narrow intervals need many battles.** The width shrinks with the square root of n: four times the battles halves it. The *What more time buys* table on a running session shows this for the current pace.
- **Overlapping intervals mean "not shown to be different".** Two teams at 62% [55–69] and 60% [53–67] may well be equally good.
- **n is battles**, unless a column says otherwise (e.g. *paired draws* in a humanlike check).

## Win rates are against a field, not the ladder

Opponents are a *field*: real sample teams plus synthesized teams, each weighted by how often its kind of team is played (from Smogon usage statistics). A win rate is "against this field, with these pilots".

- It is not a ladder rating. Use win rates to compare teams and versions measured the same way.
- The opponent *pool* (who pilots the opponent teams) is a model of a rating band. Its weights are a guess, labelled *modelled*, and every report prints them.

## Training: what "done" means

A training changes one thing at a time and keeps a change only when a paired, sequential test on fresh battles says it wins more (5% false-positive rate; it is built to detect gains of about 5 points). When a whole pass over the team finds nothing, the team is at a *local optimum*: no single tested change improves it. Training then rebuilds the team a different way (keeping your locked Pokémon), improves that version too, and the two meet in a head-to-head test. It stops by itself when two rebuilt teams in a row end up worse.

- **The result is measured on opponents the training never used.** A quarter of the opponent teams is kept aside; only the final, fresh battles against them make the headline win rate and its interval. The win rate shown *during* training is flattered, because it is the best of many candidates.
- **"Done" is not "perfect".** Teams have far too many possible combinations to test them all, and every battle has luck in it. "Done" means: from this team, none of the changes PokeLab tested won reliably more, and other starting points did not lead anywhere better. A change worth less than about 5 points can still exist.
- **If you set a time limit**, the result says so: training stopped before it had converged, and more time may still help.
- **Your own team** is measured in the same final battles when you started from a complete team, so the two numbers can be compared directly. If their intervals overlap, the difference may be smaller than it looks.

## Training settings

Rewards change what the training counts as a good battle; training settings change how it searches. With the defaults, a battle counts 1 for a win and 0 for a loss, exactly as before.

- **Clean wins and fast wins** turn each battle into a score between 0 and 1 (a win with more Pokémon left, or in fewer turns, scores higher). Changes are then compared battle by battle on the same opponents: a change is kept when it scores higher in clearly more of those paired battles (a sign test with the same error rates as before).
- **Popular opponents** shifts how often each opponent team is played: at the default, in proportion to how often the team is played online; lower is more uniform, higher focuses on the top teams.
- **Hard matchups** adds a guard: a change must also improve the worst 20% of matchups (the "mean − λ·CVaR" objective), with λ growing with the level.
- **Certainty, small improvements, unusual options, patience, keep my Pokémon** change the test's error rate (25% to 1%), the smallest gain it looks for (10 to 2.5 points), how many off-meta options it tries, how many rebuilt teams may fail before it stops, and how much better a team must be to drop one of your Pokémon.

Whatever the settings, the **result** is always the plain win rate against the held-out opponents, so trainings with different settings can be compared directly. Lower certainty makes progress faster but keeps more changes that were only lucky; the final check on fresh battles shows whether they held up.

## What to bring (4 of 6, 3 of 6)

In formats where you bring only part of your team, the training ends with a test of which Pokémon to bring and lead against each of the most common opponent teams. Each choice is played against that team in real battles, next to the bot's own pick. "Better in testing" means it won more often than the bot's own pick with less than a 20% chance that this was luck. That bar is deliberately low: with six opponents, about one such choice may be luck, which costs little because the alternatives were about as good. Those choices are used from then on, also in the final check. "About as good" means no tested choice stood out: the one shown did best or is what the bot picked, and either is a fine choice. The win counts come from 12 to 36 battles per choice, so treat close differences as ties.

## The team library

The library holds teams from public Showdown replays (the ones players chose to save), Smogon sample teams and, for VGC formats, the open team sheets of recent online tournaments (Limitless) with each player's record. Showdown publishes no list of every team played. "Played" counts public replays, "won" counts their results, and "best rating" is the highest ladder rating among those replays. A replay shows all six Pokémon at team preview but only the moves, items and abilities that came up in that battle; formats with open team sheets show complete sets. For a format too new to have Smogon's monthly statistics, the same replays tell PokeLab how the format is played.

## Selected numbers are flattered; confirmed numbers are not

Whenever PokeLab picks the best of several candidates, the winner's number is optimistic: it was picked partly because it got lucky. So:

- **Optimize** keeps a change only when a paired test on *fresh* battles says it is better (a sequential test that controls false positives at 5%).
- **Build / Explore** report win rates of the final teams from a *fresh final round*, not from the battles that selected them.
- **Confirm** plays the champion and the original on the *hold-out* opponents, which the search never saw. Quote that delta, not the search's numbers.

## Humanlike vs ceiling

A humanlike check plays each team twice against the *same* opponents: once piloted by a mid-ladder humanlike model (about 50% GXE against people), once by the strongest local engine.

- **Humanlike** is the number to choose teams by: it is closer to what you will experience.
- **Gap** = ceiling − humanlike, paired draw by draw. A small gap means the team is **forgiving**: it does not need precise play. A large gap means it rewards precise play.
- Verdicts need at least 10 paired draws. With fewer, PokeLab shows the gap without an interval.

## Game-plan rules

Rules such as "Kingambit alive at turn 5: +10 pts [+3, +16], n=2353+251, q=0.059" come from your team's logged battles.

- **Two arms, two n.** The first n is battles where the condition held, the second where it did not.
- **"At equal material"** means the comparison only uses battles with the same number of mons left on each side at that turn. So the rule says "keeping *this* mon alive matters more than keeping another one", not just "you were winning".
- **q** is the false-discovery-adjusted p-value. Hundreds of rules are tested per team; only those with q ≤ 0.10 are shown, so roughly at most 1 in 10 shown rules is a fluke.
- **They are associations**, lead rules included: the bots choose their leads from the matchup at team preview, so a lead that wins more may also be the lead chosen in easier matchups.
- **Who played matters.** A plan learned from bot-piloted battles describes bot play. The first line of every plan says which pilots played its battles.

## Damage calcs and speed

The cheat sheet uses @smogon/calc against each threat's most common set. Next to each calc it shows how often that answer actually KO'd the threat in your logged battles. When the two disagree strongly, the answer is marked and demoted: trust the logs over the calc.

## What PokeLab never does

It never connects to the public ladder or to a game in progress. Replay review only accepts finished games.
