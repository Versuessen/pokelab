# Replay review: local-test

pl1c636ebam (p1) vs pl1c636ebao | gen9ou | lost in 75 turns

Your team: Slowking-Galar, Cinderace, Great Tusk, Kingambit, Kyurem, Zapdos  
Their team: Walking Wake, Ceruledge, Cresselia, Great Tusk, Ninetales, Zarude  
Leads: Kingambit vs Great Tusk | your Tera: Great Tusk (Ice) on turn 31

## Where the game left the plan

- ~ You led Kingambit; vs similar teams the plan's best lead is Great Tusk (79%, n=19) vs Kingambit 57% (n=16) – intervals overlap, so this is a small deviation

Plan rules come from 2582 logged battles (all pilots (scripted 2486, metamon 30, subproc 28, metamon:Abra 26, metamon:Kadabra3 6, metamon:SmallRLGen9Beta 6); fewer than 400 battles with the humanlike pilot metamon:Abra); each is FDR-controlled and shown with its n.

## Turns where the engine disagreed most

metamon:Kakuna (checkpoint 34) read the game from your side: it would have made your move in **32%** of 80 decisions. Turns ranked by the critic's advantage of your move (Q(s, your move) − V(s); more negative = worse in its estimate):

| turn | you | vs | you played (engine prob.) | engine wanted (prob.) | advantage |
|---:|---|---|---|---|---:|
| 44 | Great Tusk | Cresselia | switch to Zapdos (0%) | Ice Spinner (95%) | -277.2 |
| 56 | Zapdos | Cresselia | Volt Switch (0%) | Roost (52%) | -147.5 |
| 31 | Great Tusk | Walking Wake | Tera + Headlong Rush (0%) | Headlong Rush (94%) | -102.8 |
| 54 | Zapdos | Cresselia | Volt Switch (0%) | Roost (98%) | -100.8 |
| 58 | Zapdos | Cresselia | Volt Switch (0%) | Roost (97%) | -77.6 |

The engine reconstructs hidden information (sets, items) with Metamon's team predictor, so a disagreement can come from a wrong guess about the opponent's set. Treat these as turns to look at again, not verdicts.