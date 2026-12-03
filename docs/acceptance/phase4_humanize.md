# Humanized evaluation: humanize-20261203-202751-4384

Format **gen9ou** | field `gen9ou-2026-11-1500-d8a8719f` (hold-out split) | 272 battles | source session `build-20261202-233304-e485`

## Who played

- **My seat, humanlike:** `metamon:Abra` (samples its actions)
- **My seat, ceiling:** `metamon:Kakuna` (strongest available engine)
- **Opponents:** pool `ladder-1500@v1#98f27c49`; weights are **modelled** (config/pools/ladder-1500.yaml), not measured on the ladder

| weight | policy | member | documented strength |
|---:|---|---|---|
| 20.0% | `scripted` | weak | poke-env heuristic + PokeLab gimmick patch; stands in for weak / new… |
| 25.0% | `metamon:SmallRLGen9Beta` | replay-trained | offline RL purely on human Gen 9 replays; Metamon's docstring puts it… |
| 40.0% | `metamon:Abra` | mid-ladder | ~50% GXE vs humans |
| 15.0% | `metamon:Kakuna` | strong | ~71% GXE vs humans |

## Humanlike vs ceiling

| team | humanlike | ceiling | gap (ceiling − humanlike, paired) | verdict |
|---|---|---|---|---|
| #1 Iron Treads, Walking Wake, Hatterene, Iron Valiant (+Barraskewda, Pelipper) | 67.9% [49.3%–82.1%], n=28 | 76.9% [57.9%–89.0%], n=26 | +11.5 pts [-19.1, +42.2], 13 paired draws | unclear (CI too wide) |
| #2 Kyurem, Ting-Lu, Hatterene, Iron Treads | 53.8% [35.5%–71.2%], n=26 | 78.6% [60.5%–89.8%], n=28 | +23.1 pts [-7.2, +53.3], 13 paired draws | unclear (CI too wide) |
| #3 Gholdengo, Great Tusk, Samurott-Hisui, Zapdos | 78.6% [60.5%–89.8%], n=28 | 88.5% [71.0%–96.0%], n=26 | +7.7 pts [-22.5, +37.9], 13 paired draws | unclear (CI too wide) |
| #4 Gholdengo, Great Tusk, Samurott-Hisui, Ting-Lu | 42.9% [26.5%–60.9%], n=28 | 53.6% [35.8%–70.5%], n=28 | +10.7 pts [-17.7, +39.2], 14 paired draws | unclear (CI too wide) |
| #5 Raging Bolt, Corviknight, Iron Treads, Iron Valiant | 71.4% [52.9%–84.7%], n=28 | 96.2% [81.1%–99.3%], n=26 | +19.2 pts [-11.0, +49.5], 13 paired draws | unclear (CI too wide) |
| **all finalists, pooled** | | | +14.4 pts [+2.2, +26.6], 66 paired draws | |

### Humanlike win rate by opponent policy

| team | `scripted` | `metamon:SmallRLGen9Beta` | `metamon:Abra` | `metamon:Kakuna` |
|---|---|---|---|---|
| #1 Iron Treads, Walking Wake, Hatterene, Iron Valiant (+Barraskewda, Pelipper) | 83.3% [43.6%–97.0%] n=6 | 66.7% [30.0%–90.3%] n=6 | 57.1% [32.6%–78.6%] n=14 | 100.0% [34.2%–100.0%] n=2 |
| #2 Kyurem, Ting-Lu, Hatterene, Iron Treads | 100.0% [51.0%–100.0%] n=4 | 50.0% [18.8%–81.2%] n=6 | 70.0% [39.7%–89.2%] n=10 | 0.0% [0.0%–39.0%] n=6 |
| #3 Gholdengo, Great Tusk, Samurott-Hisui, Zapdos | 100.0% [51.0%–100.0%] n=4 | 66.7% [30.0%–90.3%] n=6 | 81.2% [57.0%–93.4%] n=16 | 50.0% [9.5%–90.5%] n=2 |
| #4 Gholdengo, Great Tusk, Samurott-Hisui, Ting-Lu | 100.0% [51.0%–100.0%] n=4 | 100.0% [34.2%–100.0%] n=2 | 35.7% [16.3%–61.2%] n=14 | 12.5% [2.2%–47.1%] n=8 |
| #5 Raging Bolt, Corviknight, Iron Treads, Iron Valiant | 100.0% [80.6%–100.0%] n=16 | 75.0% [30.1%–95.4%] n=4 | 12.5% [2.2%–47.1%] n=8 | – |

## How to read this

- **Humanlike** is the number to expect when a mid-ladder player pilots the team; it is the one to choose teams by.
- **Gap** is how much a team gains from precise play. Both arms faced the *same* opponent teams and opponent policies (paired), so opponent luck cancels. A small gap means the team is **forgiving**.
- Verdicts need ≥10 paired draws: *forgiving* = whole gap CI below 5 pts; *needs precise play* = whole CI above 5 pts; otherwise *unclear*.
- All win rates are against these local bots and this modelled pool. They are not ladder predictions. Opponent teams are from the hold-out split, which the search that produced these teams never saw.
- Intervals: Wilson 95 % for win rates; Student-t 95 % on the paired per-draw differences for the gap.