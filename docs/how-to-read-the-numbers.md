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
- **They are associations.** Lead rules are the exception when the leads were assigned at random (the scripted pilot does this). The plan says which applies.
- **Who played matters.** A plan learned from bot-piloted battles describes bot play. The first line of every plan says which pilots played its battles.

## Damage calcs and speed

The cheat sheet uses @smogon/calc against each threat's most common set. Next to each calc it shows how often that answer actually KO'd the threat in your logged battles. When the two disagree strongly, the answer is marked and demoted: trust the logs over the calc.

## What PokeLab never does

It never connects to the public ladder or to a game in progress. Replay review only accepts finished games.
