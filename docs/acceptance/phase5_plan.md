# Game plan: Slowking-Galar, Cinderace, Great Tusk, Kingambit, Kyurem, Zapdos

Team `8c409ed96139` | gen9ou | built 2026-12-03 23:21 from **2650 logged battles** (all pilots (scripted 2486, metamon:Abra 94, metamon 30, subproc 28, metamon:Kadabra3 6, metamon:SmallRLGen9Beta 6); fewer than 400 battles with the humanlike pilot metamon:Abra) | overall 69% | usage gen9ou-1500@2026-11

> Every number below comes from logged battles against local bots, with its n. Rules are associations, filtered for false discoveries; they describe how this team's battles went, not guaranteed causes. This is a study aid for offline prep.

## Identity

- **Archetype:** bulky offense
- **Win conditions:** Kingambit, Kyurem (largest share of KOs in wins)

| mon | item | Tera | roles | KOs / battle | share of KOs in wins |
|---|---|---|---|---:|---:|
| Slowking-Galar | Colbur Berry | Water | pivot, speed_control, weather_move_snow | 0.31 | 6% |
| Cinderace | Heavy-Duty Boots | Flying | defensive, hazard_removal, pivot | 0.68 | 13% |
| Great Tusk | Leftovers | Ice | defensive, hazard_removal | 0.95 | 18% |
| Kingambit | Leftovers | Ghost | offensive, priority, setup | 1.14 | 23% |
| Kyurem | Choice Specs | Ice | offensive, wallbreaker | 1.1 | 22% |
| Zapdos | Heavy-Duty Boots | Grass | defensive, pivot, recovery, speed_control, wall | 0.96 | 18% |

**Preserve:** Zapdos (alive at turn 5: +11 pts [+5, +18] at equal material, n=2424+226, q=0.028); Kingambit (alive at turn 5: +10 pts [+3, +16] at equal material, n=2397+253, q=0.055); Kyurem (alive at turn 5: +7 pts [+2, +12] at equal material, n=2212+438, q=0.083)

**Fine to trade early:** Slowking-Galar (alive at turn 5: -17 pts [-22, -12] at equal material, n=2284+366, q=0.000); Cinderace (alive at turn 10: -8 pts [-12, -4] at equal material, n=1924+717, q=0.005)

*Battles where these were still alive went worse than battles with the same number of mons left where they had already gone: they do their job early (pivoting, absorbing a hit), so don't over-preserve them.*

## Team preview

Lead = the lead with the highest win rate in that matchup, shrunk toward the matchup average (needs ≥ 3 leads with ≥ 10 battles each). Picking the best of six flatters it, so **better?** says whether that lead beats the other leads after false-discovery control (✓ = yes, with the difference; blank = not shown to be better, any lead is fine). Leads were random in 95% of these battles (the scripted pilot picks leads uniformly), so lead comparisons are close to a randomized experiment. In singles all six come, so the back line is everything else; *keep healthy* is the mon whose survival matters most there (equal-material rule).

| matchup | battles | team WR | lead | lead WR [95% CI] (n) | better? | keep healthy |
|---|---:|---:|---|---|---|---|
| vs Great Tusk | 852 | 63% | Slowking-Galar | 69% [61–76%] (n=146) |  | Kingambit to turn 5 (+22 pts, q=0.04) |
| vs Gholdengo | 751 | 70% | Slowking-Galar | 76% [68–83%] (n=125) |  | Kingambit to turn 5 (+20 pts, q=0.05) |
| vs Kingambit | 890 | 69% | Cinderace | 73% [65–80%] (n=124) |  | Kyurem to turn 10 (+11 pts, q=0.04) |
| vs Ogerpon-Wellspring | 569 | 75% | Slowking-Galar | 78% [68–85%] (n=85) |  | Zapdos to turn 5 (+20 pts, q=0.09) |
| vs Zamazenta | 775 | 70% | Kyurem | 72% [65–79%] (n=145) |  | Kingambit to turn 10 (+16 pts, q=0.08) |
| vs Dragonite | 664 | 70% | Slowking-Galar | 75% [67–82%] (n=117) |  | – |
| vs Iron Valiant | 599 | 68% | Kyurem | 72% [63–80%] (n=112) |  | Great Tusk to turn 10 (+14 pts, q=0.04) |
| vs Raging Bolt | 416 | 64% | Great Tusk | 75% [64–83%] (n=75) |  | Kingambit to turn 20 (+27 pts, q=0.10) |
| vs Hatterene | 499 | 73% | Slowking-Galar | 84% [74–91%] (n=75) |  | Kingambit to turn 5 (+27 pts, q=0.01) |
| vs Slowking-Galar | 196 | 74% | Great Tusk | 87% [71–95%] (n=31) |  | Kyurem to turn 15 (+17 pts, q=0.09) |
| vs Cinderace | 326 | 56% | Slowking-Galar | 73% [59–83%] (n=48) |  | Kyurem to turn 5 (+32 pts, q=0.00) |
| vs Landorus-Therian | 417 | 64% | Slowking-Galar | 72% [61–81%] (n=72) |  | Zapdos to turn 5 (+36 pts, q=0.01) |
| vs Iron Treads | 402 | 70% | Slowking-Galar | 78% [67–87%] (n=65) |  | – |
| vs Glimmora | 358 | 67% | Great Tusk | 78% [65–86%] (n=58) |  | – |
| vs Corviknight | 342 | 85% | Kyurem | 91% [82–96%] (n=66) |  | Zapdos to turn 5 (+38 pts, q=0.07) |
| vs Kyurem | 272 | 57% | Great Tusk | 74% [60–84%] (n=46) | ✓ +21 pts (q=0.09) | Kingambit to turn 5 (+29 pts, q=0.08) |
| vs Gliscor | 444 | 78% | Zapdos | 89% [78–94%] (n=61) |  | – |
| vs Dragapult | 252 | 75% | Zapdos | 92% [79–97%] (n=38) | ✓ +20 pts (q=0.08) | Kyurem to turn 10 (+19 pts, q=0.10) |
| vs Samurott-Hisui | 379 | 69% | Slowking-Galar | 80% [67–88%] (n=54) |  | Zapdos to turn 5 (+28 pts, q=0.06) |
| vs Alomomola | 194 | 77% | Slowking-Galar | 89% [75–96%] (n=36) |  | – |
| vs Darkrai | 395 | 64% | Cinderace | 74% [62–83%] (n=61) |  | Kyurem to turn 5 (+21 pts, q=0.10) |
| vs Ting-Lu | 313 | 67% | Great Tusk | 76% [62–85%] (n=49) |  | Kingambit to turn 20 (+34 pts, q=0.00) |
| vs Iron Moth | 60 | 50% | Kingambit | 40% [17–69%] (n=10) |  | – |
| vs Walking Wake | 146 | 43% | Great Tusk | 52% [34–69%] (n=27) |  | – |
| vs Ceruledge | 258 | 55% | Great Tusk | 64% [50–77%] (n=45) |  | Kingambit to turn 10 (+30 pts, q=0.01) |
| vs bulky offense | 1125 | 75% | Slowking-Galar | 81% [75–86%] (n=189) |  | Zapdos to turn 5 (+21 pts, q=0.02) |
| vs hyper offense | 503 | 60% | Zapdos | 65% [54–75%] (n=74) |  | Kingambit to turn 10 (+16 pts, q=0.06) |
| vs balance | 455 | 77% | Slowking-Galar | 81% [70–88%] (n=73) |  | – |
| vs sun | 164 | 54% | Slowking-Galar | 68% [49–82%] (n=28) |  | Kingambit to turn 5 (+37 pts, q=0.09) |
| vs rain | 112 | 62% | Great Tusk | 88% [66–97%] (n=17) |  | Kingambit to turn 10 (+49 pts, q=0.00) |
| vs snow | 76 | 67% | Slowking-Galar | 92% [65–99%] (n=12) |  | – |
| vs stall | 46 | 70% | – | too few battles |  | – |

## Threat cheat sheet

Answers in priority order from damage calcs (@smogon/calc, the threat's most common set) and speed; *logged* = how often that mon KO'd the threat / was KO'd by it in these battles.

### Great Tusk
Likely: Heavy-Duty Boots, Protosynthesis, Tera Steel; Rapid Spin, Headlong Rush, Ice Spinner, Stealth Rock; speed 300

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Kyurem | outspeeds and OHKOs | Blizzard 242–285% | Headlong Rush 55–65% | 317 | 133 / 35 |
| Zapdos | survives a hit and OHKOs | Hurricane 129–153% | Ice Spinner 37–44% | 236 | 383 / 103 |
| Great Tusk | no good answer | Close Combat 41–48% | Headlong Rush 41–48% | 300 | 74 / 65 |
| Kingambit | no good answer | Iron Head 32–37% | Headlong Rush 90–106% | 165 | 40 / 91 |

<small>252 SpA Choice Specs Kyurem Blizzard vs. 0 HP / 0 SpD Great Tusk: 896-1056 (241.5 - 284.6%) -- guaranteed OHKO</small>
<small>252 Atk Great Tusk Headlong Rush vs. 0 HP / 0 Def Kyurem: 216-255 (55.2 - 65.2%) -- guaranteed 2HKO</small>

### Gholdengo
Likely: Air Balloon, Good as Gold, Tera Fairy; Shadow Ball, Make It Rain, Recover, Nasty Plot; speed 293

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Cinderace | outspeeds and OHKOs | Pyro Ball 101–119% | Shadow Ball 47–56% | 370 | 122 / 37 |
| Kingambit | takes < 50% and 2HKOs | Sucker Punch 86–102% | Make It Rain 30–36% | 165 | 435 / 23 |
| Zapdos | no good answer | Volt Switch 32–37% | Shadow Ball 38–45% | 236 | 8 / 14 |
| Slowking-Galar | no good answer | Sludge Bomb 0–0% | Shadow Ball 48–57% | 58 | 17 / 86 |

<small>32 Atk Cinderace Pyro Ball vs. 0 HP / 0 Def Gholdengo: 318-374 (100.9 - 118.7%) -- guaranteed OHKO</small>
<small>252 SpA Gholdengo Shadow Ball vs. 224 HP / 0 SpD Cinderace: 169-199 (47.3 - 55.7%) -- 77.3% chance to 2HKO</small>

### Kingambit
Likely: Leftovers, Supreme Overlord, Tera Ghost; Sucker Punch, Swords Dance, Iron Head, Kowtow Cleave; speed 136

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Great Tusk | outspeeds and OHKOs | Close Combat 161–191% | Iron Head 31–36% | 300 | 218 / 14 |
| Kingambit | outspeeds and OHKOs | Low Kick 105–124% | Kowtow Cleave 18–21% | 165 | 153 / 99 |
| Cinderace | outspeeds, 2HKOs, survives | Pyro Ball 64–76% | Kowtow Cleave 56–66% | 370 | 185 / 114 |
| Kyurem | outspeeds, 2HKOs, survives | Earth Power 83–98% | Iron Head 83–98% | 317 | 189 / 227 |

<small>200 Atk Great Tusk Close Combat vs. 252 HP / 0 Def Kingambit: 652-772 (161.3 - 191%) -- guaranteed OHKO</small>
<small>252+ Atk Kingambit Iron Head vs. 56 HP / 0 Def Great Tusk: 118-139 (30.6 - 36.1%) -- guaranteed 4HKO after Leftovers recovery</small>

### Roaring Moon
Likely: Booster Energy, Protosynthesis, Tera Flying; Knock Off, Dragon Dance, Earthquake, Acrobatics; speed 370

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Great Tusk | survives a hit and OHKOs | Close Combat 144–170% | Acrobatics 26–31% | 300 | 0 / 0 |
| Kyurem | survives a hit and OHKOs | Blizzard 151–178% | Knock Off 47–55% | 317 | 0 / 0 |
| Kingambit | survives a hit and OHKOs | Low Kick 112–132% | Earthquake 52–62% | 165 | 0 / 0 |
| Zapdos | no good answer | Hurricane 41–48% | Knock Off 35–42% | 236 | 0 / 0 |

<small>200 Atk Great Tusk Close Combat vs. 0 HP / 0 Def Roaring Moon: 506-596 (144.1 - 169.8%) -- guaranteed OHKO</small>
<small>252 Atk Roaring Moon Acrobatics (55 BP) vs. 56 HP / 0 Def Great Tusk: 102-120 (26.4 - 31.1%) -- 7.8% chance to 4HKO after Leftovers recovery</small>

### Ogerpon-Wellspring
Likely: Wellspring Mask, Water Absorb, Tera Water; Ivy Cudgel, Swords Dance, Play Rough, Horn Leech; speed 350

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Kyurem | survives a hit and OHKOs | Freeze-Dry 237–279% | Play Rough 62–74% | 317 | 77 / 29 |
| Zapdos | takes < 50% and 2HKOs | Hurricane 100–118% | Ivy Cudgel 39–46% | 236 | 150 / 28 |
| Slowking-Galar | trades: 2HKOs, survives one hit | Sludge Bomb 72–86% | Ivy Cudgel 52–62% | 58 | 82 / 59 |
| Great Tusk | trades: 2HKOs, survives one hit | Close Combat 73–86% | Ivy Cudgel 76–90% | 300 | 59 / 147 |

<small>252 SpA Choice Specs Kyurem Freeze-Dry vs. 0 HP / 4 SpD Ogerpon-Wellspring: 712-840 (236.5 - 279%) -- guaranteed OHKO</small>
<small>252 Atk Wellspring Mask Ogerpon-Wellspring Play Rough vs. 0 HP / 0 Def Kyurem: 244-288 (62.4 - 73.6%) -- guaranteed 2HKO</small>

### Zamazenta
Likely: Leftovers, Dauntless Shield, Tera Steel; Crunch, Close Combat, Body Press, Heavy Slam; speed 412

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Zapdos | takes < 50% and 2HKOs | Hurricane 78–93% | Close Combat 19–23% | 236 | 231 / 65 |
| Great Tusk | takes < 50% and 2HKOs | Close Combat 52–61% | Close Combat 38–45% | 300 | 140 / 102 |
| Slowking-Galar | walls it (takes < 34%) (but logs: KO'd by it 358x vs 89x) | Sludge Bomb 29–34% | Crunch 23–27% | 58 | 89 / 358 |
| Cinderace | no good answer | Pyro Ball 42–49% | Close Combat 66–78% | 370 | 106 / 146 |

<small>8 SpA Zapdos Hurricane vs. 0 HP / 4 SpD Zamazenta: 254-302 (78.1 - 92.9%) -- guaranteed 2HKO after Leftovers recovery</small>
<small>252 Atk Zamazenta Close Combat vs. 248 HP / 252+ Def Zapdos: 74-87 (19.3 - 22.7%) -- possible 5HKO</small>

### Dragonite
Likely: Heavy-Duty Boots, Multiscale, Tera Normal; Dragon Dance, Extreme Speed, Earthquake, Roost; speed 259

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Kyurem | outspeeds and OHKOs | Blizzard 166–196% | Earthquake 34–40% | 317 | 169 / 12 |
| Great Tusk | outspeeds, 2HKOs, survives | Ice Spinner 55–65% | Earthquake 25–30% | 300 | 203 / 78 |
| Zapdos | walls it (takes < 34%) (but logs: KO'd by it 148x vs 51x) | Hurricane 22–26% | Extreme Speed 21–24% | 236 | 51 / 148 |
| Kingambit | no good answer | Iron Head 24–28% | Earthquake 56–66% | 165 | 113 / 105 |

<small>252 SpA Choice Specs Kyurem Blizzard vs. 0 HP / 4 SpD Multiscale Dragonite: 536-632 (165.9 - 195.6%) -- guaranteed OHKO</small>
<small>252+ Atk Dragonite Earthquake vs. 0 HP / 0 Def Kyurem: 134-158 (34.2 - 40.4%) -- guaranteed 3HKO</small>

### Iron Valiant
Likely: Booster Energy, Quark Drive, Tera Ghost; Moonblast, Shadow Ball, Calm Mind, Thunderbolt; speed 364

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Zapdos | survives a hit and OHKOs | Hurricane 150–177% | Moonblast 42–50% | 236 | 67 / 56 |
| Slowking-Galar | survives a hit and OHKOs | Sludge Bomb 110–129% | Shadow Ball 30–36% | 58 | 150 / 109 |
| Kingambit | survives a hit and OHKOs | Iron Head 112–133% | Moonblast 45–53% | 165 | 63 / 32 |
| Kyurem | survives a hit and OHKOs | Blizzard 140–165% | Moonblast 82–97% | 317 | 106 / 66 |

<small>8 SpA Zapdos Hurricane vs. 0 HP / 4 SpD Iron Valiant: 434-512 (150.1 - 177.1%) -- guaranteed OHKO</small>
<small>252 SpA Iron Valiant Moonblast vs. 248 HP / 0 SpD Zapdos: 160-190 (41.7 - 49.6%) -- guaranteed 3HKO</small>

### Raging Bolt
Likely: Booster Energy, Protosynthesis, Tera Fairy; Thunderclap, Thunderbolt, Dragon Pulse, Calm Mind; speed 249

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Kyurem | outspeeds and OHKOs | Blizzard 152–180% | Dragon Pulse 88–104% | 317 | 134 / 20 |
| Great Tusk | outspeeds and OHKOs | Headlong Rush 105–124% | Dragon Pulse 69–81% | 300 | 90 / 63 |
| Slowking-Galar | no good answer | Sludge Bomb 30–35% | Thunderbolt 30–36% | 58 | 23 / 54 |
| Kingambit | no good answer | Low Kick 41–48% | Thunderbolt 51–61% | 165 | 52 / 78 |

<small>252 SpA Choice Specs Kyurem Blizzard vs. 0 HP / 0 SpD Raging Bolt: 594-702 (151.9 - 179.5%) -- guaranteed OHKO</small>
<small>252+ SpA Raging Bolt Dragon Pulse vs. 0 HP / 4 SpD Kyurem: 344-408 (87.9 - 104.3%) -- 25% chance to OHKO</small>

### Hatterene
Likely: Leftovers, Magic Bounce, Tera Water; Draining Kiss, Nuzzle, Mystical Fire, Psychic Noise; speed 107

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Slowking-Galar | takes < 50% and 2HKOs | Sludge Bomb 64–76% | Psychic Noise 19–23% | 58 | 83 / 16 |
| Kyurem | outspeeds, 2HKOs, survives | Blizzard 82–97% | Draining Kiss 39–47% | 317 | 116 / 43 |
| Kingambit | outspeeds, 2HKOs, survives | Iron Head 72–86% | Mystical Fire 43–51% | 165 | 122 / 9 |
| Zapdos | no good answer | Hurricane 44–52% | Psychic Noise 30–36% | 236 | 61 / 41 |

<small>0 SpA Slowking-Galar Sludge Bomb vs. 252 HP / 0 SpD Hatterene: 204-242 (64.1 - 76.1%) -- guaranteed 2HKO after Leftovers recovery</small>
<small>0 SpA Hatterene Psychic Noise vs. 252 HP / 188+ SpD Slowking-Galar: 76-90 (19.2 - 22.8%) -- possible 5HKO</small>

### Slowking-Galar
Likely: Heavy-Duty Boots, Regenerator, Tera Water; Sludge Bomb, Chilly Reception, Future Sight, Thunder Wave; speed 86

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Great Tusk | outspeeds and OHKOs | Headlong Rush 116–137% | Sludge Bomb 23–27% | 300 | 19 / 2 |
| Kingambit | outspeeds, 2HKOs, survives | Sucker Punch 78–93% | Sludge Bomb 0–0% | 165 | 35 / 3 |
| Kyurem | outspeeds, 2HKOs, survives | Earth Power 51–60% | Sludge Bomb 29–35% | 317 | 35 / 1 |
| Slowking-Galar | walls it (takes < 34%) | Sludge Bomb 9–11% | Sludge Bomb 10–11% | 58 | 8 / 4 |

<small>200 Atk Great Tusk Headlong Rush vs. 252 HP / 4 Def Slowking-Galar: 458-540 (116.2 - 137%) -- guaranteed OHKO</small>
<small>0 SpA Slowking-Galar Sludge Bomb vs. 56 HP / 0 SpD Great Tusk: 87-103 (22.5 - 26.7%) -- possible 5HKO</small>

### Cinderace
Likely: Heavy-Duty Boots, Libero, Tera Fire; Pyro Ball, Court Change, U-turn, Will-O-Wisp; speed 370

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Great Tusk | survives a hit and OHKOs | Headlong Rush 160–189% | Pyro Ball 37–44% | 300 | 107 / 35 |
| Kyurem | survives a hit and OHKOs | Earth Power 124–146% | Pyro Ball 51–60% | 317 | 37 / 60 |
| Zapdos | takes < 50% and 2HKOs | Hurricane 61–72% | Pyro Ball 38–45% | 236 | 43 / 60 |
| Kingambit | trades: 2HKOs, survives one hit | Sucker Punch 55–65% | Pyro Ball 82–97% | 165 | 38 / 31 |

<small>200 Atk Great Tusk Headlong Rush vs. 0 HP / 0 Def Cinderace: 482-570 (160.1 - 189.3%) -- guaranteed OHKO</small>
<small>252 Atk Cinderace Pyro Ball vs. 56 HP / 0 Def Great Tusk: 144-169 (37.4 - 43.8%) -- 99.9% chance to 3HKO after Leftovers recovery</small>

### Landorus-Therian
Likely: Rocky Helmet, Intimidate, Tera Water; Stealth Rock, Taunt, Earth Power, Grass Knot; speed 309

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Kyurem | outspeeds and OHKOs | Blizzard 339–400% | Earth Power 28–33% | 317 | 65 / 9 |
| Zapdos | walls it (takes < 34%) | Hurricane 46–54% | Grass Knot 9–10% | 236 | 75 / 25 |
| Great Tusk | trades: 2HKOs, survives one hit | Ice Spinner 96–114% | Grass Knot 77–91% | 300 | 129 / 91 |
| Slowking-Galar | no good answer | Sludge Bomb 16–20% | Earth Power 37–43% | 58 | 1 / 78 |

<small>252 SpA Choice Specs Kyurem Blizzard vs. 252 HP / 0 SpD Landorus-Therian: 1296-1528 (339.2 - 400%) -- guaranteed OHKO</small>
<small>0 SpA Landorus-Therian Earth Power vs. 0 HP / 4 SpD Kyurem: 109-130 (27.8 - 33.2%) -- guaranteed 4HKO</small>

### Iron Treads
Likely: Booster Energy, Quark Drive, Tera Ghost; Rapid Spin, Earthquake, Stealth Rock, Ice Spinner; speed 342

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Kyurem | survives a hit and OHKOs | Earth Power 122–144% | Earthquake 41–49% | 317 | 87 / 33 |
| Great Tusk | survives a hit and OHKOs | Close Combat 102–120% | Ice Spinner 32–38% | 300 | 128 / 39 |
| Kingambit | trades: 2HKOs, survives one hit | Low Kick 79–93% | Earthquake 68–80% | 165 | 51 / 46 |
| Zapdos | no good answer | Hurricane 30–36% | Ice Spinner 33–39% | 236 | 57 / 81 |

<small>252 SpA Choice Specs Kyurem Earth Power vs. 0 HP / 4 SpD Iron Treads: 392-462 (122.1 - 143.9%) -- guaranteed OHKO</small>
<small>252 Atk Iron Treads Earthquake vs. 0 HP / 0 Def Kyurem: 160-190 (40.9 - 48.5%) -- guaranteed 3HKO</small>

### Glimmora
Likely: Red Card, Toxic Debris, Tera Ghost; Earth Power, Stealth Rock, Power Gem, Spikes; speed 298

| answer | why | you hit | it hits you | speed | logged KO / KO'd |
|---|---|---|---|---:|---:|
| Great Tusk | outspeeds and OHKOs | Headlong Rush 271–321% | Earth Power 43–50% | 300 | 40 / 8 |
| Kyurem | outspeeds and OHKOs | Earth Power 228–268% | Power Gem 74–86% | 317 | 87 / 5 |
| Kingambit | survives a hit and OHKOs | Iron Head 106–125% | Earth Power 60–71% | 165 | 122 / 56 |
| Slowking-Galar | no good answer | Sludge Bomb 10–12% | Earth Power 36–42% | 58 | 16 / 64 |

<small>200 Atk Great Tusk Headlong Rush vs. 0 HP / 0 Def Glimmora: 832-984 (271 - 320.5%) -- guaranteed OHKO</small>
<small>252 SpA Glimmora Earth Power vs. 56 HP / 0 SpD Great Tusk: 164-193 (42.5 - 50.1%) -- guaranteed 3HKO after Leftovers recovery</small>

## Decision rules mined from the logs

1253 rules tested as one family (each arm n >= 15); 140 survive Benjamini-Hochberg at q = 0.1. Each rule shows both arms with n, the difference with its 95% CI, and the Benjamini–Hochberg q-value. Only survivors appear. 'Alive' rules compare battles with the same number of mons left on each side at that turn (Mantel–Haenszel), so they measure which mon is missing, not who is ahead.

### Leads

- **vs snow** – leading Zapdos: 31% (n=16) vs other leads: 77% (n=60); **-45.4 pts** [-64.7, -18.2], q=0.037
- **vs teams with Kyurem** – leading Kingambit: 38% (n=48) vs other leads: 61% (n=224); **-23.2 pts** [-37.0, -7.6], q=0.059
- **vs teams with Kyurem** – leading Great Tusk: 74% (n=46) vs other leads: 53% (n=226); **+20.8 pts** [+5.3, +33.2], q=0.094
- **vs teams with Dragapult** – leading Zapdos: 92% (n=38) vs other leads: 72% (n=214); **+19.7 pts** [+5.6, +27.9], q=0.084
- **vs teams with Hatterene** – leading Kingambit: 61% (n=85) vs other leads: 75% (n=414); **-13.9 pts** [-25.3, -3.3], q=0.098
- **all battles** – leading Slowking-Galar: 75% (n=435) vs other leads: 68% (n=2215); **+6.4 pts** [+1.7, +10.7], q=0.091

### Terastallization

- **vs teams with Cinderace** – Tera on Zapdos: 32% (n=37) vs Tera on another mon: 59% (n=289); **-26.7 pts** [-40.7, -9.6], q=0.046
- **vs teams with Raging Bolt** – Tera on Kingambit: 42% (n=40) vs Tera on another mon: 66% (n=375); **-23.9 pts** [-38.6, -7.8], q=0.068
- **vs teams with Iron Valiant** – Tera on Great Tusk: 55% (n=130) vs Tera on another mon: 72% (n=380); **-16.7 pts** [-26.3, -7.2], q=0.022
- **vs teams with Dragapult** – Tera on Kyurem: 63% (n=68) vs Tera on another mon: 80% (n=183); **-16.5 pts** [-29.5, -4.3], q=0.091
- **vs teams with Gliscor** – Tera by turn 5: 76% (n=367) vs later or no Tera: 90% (n=77); **-13.9 pts** [-20.7, -4.2], q=0.078
- **all battles** – no Tera at all: 59% (n=140) vs Tera used: 70% (n=2510); **-11.4 pts** [-19.9, -3.4], q=0.077

### Who to preserve (compared at equal material)

- **vs rain** – Kingambit alive at turn 10: 79% (n=75) vs Kingambit already down: 30% (n=37); **+49.3 pts** (at equal material) [+30.8, +67.9], q=0.001
- **vs teams with Corviknight** – Zapdos alive at turn 5: 87% (n=327) vs Zapdos already down: 40% (n=15); **+38.1 pts** (at equal material) [+10.0, +66.2], q=0.068
- **vs sun** – Slowking-Galar alive at turn 5: 52% (n=141) vs Slowking-Galar already down: 65% (n=23); **-36.8 pts** (at equal material) [-57.8, -15.7], q=0.068
- **vs sun** – Kingambit alive at turn 5: 59% (n=146) vs Kingambit already down: 17% (n=18); **+36.5 pts** (at equal material) [+19.6, +53.4], q=0.086
- **vs teams with Landorus-Therian** – Zapdos alive at turn 5: 68% (n=380) vs Zapdos already down: 19% (n=37); **+35.5 pts** (at equal material) [+20.2, +50.8], q=0.007
- **vs teams with Ting-Lu** – Kingambit alive at turn 20: 83% (n=53) vs Kingambit already down: 47% (n=92); **+34.2 pts** (at equal material) [+21.8, +46.6], q=0.003
- **vs rain** – Slowking-Galar alive at turn 15: 52% (n=31) vs Slowking-Galar already down: 66% (n=64); **-32.1 pts** (at equal material) [-50.6, -13.5], q=0.068
- **vs teams with Cinderace** – Kyurem alive at turn 5: 61% (n=259) vs Kyurem already down: 36% (n=67); **+31.9 pts** (at equal material) [+19.6, +44.2], q=0.002
- … 96 more in the full list (plan JSON / HTML appendix)

### Who must not fall first

- **vs teams with Kyurem** – Kingambit first to faint: 24% (n=29) vs another mon first: 60% (n=243); **-36.4 pts** [-49.7, -17.3], q=0.010
- **vs sun** – Kingambit first to faint: 24% (n=17) vs another mon first: 57% (n=145); **-33.7 pts** [-49.7, -8.6], q=0.096
- **vs sun** – Cinderace first to faint: 30% (n=27) vs another mon first: 59% (n=135); **-28.9 pts** [-44.8, -8.2], q=0.096
- **vs teams with Kyurem** – Zapdos first to faint: 34% (n=47) vs another mon first: 61% (n=225); **-27.3 pts** [-40.7, -11.6], q=0.027
- **vs teams with Glimmora** – Zapdos first to faint: 47% (n=45) vs another mon first: 70% (n=313); **-23.3 pts** [-37.9, -8.1], q=0.056
- **vs teams with Cinderace** – Slowking-Galar first to faint: 75% (n=53) vs another mon first: 52% (n=272); **+23.3 pts** [+9.0, +34.5], q=0.042
- **vs teams with Landorus-Therian** – Zapdos first to faint: 45% (n=53) vs another mon first: 66% (n=361); **-20.6 pts** [-34.1, -6.5], q=0.073
- **vs balance** – Zapdos first to faint: 59% (n=51) vs another mon first: 79% (n=401); **-20.0 pts** [-34.1, -6.8], q=0.047
- … 16 more in the full list (plan JSON / HTML appendix)

## How to read this

- **n** is battles. Intervals are 95%: Wilson for single win rates, Newcombe for raw differences, Mantel–Haenszel (Sato variance) for equal-material differences (equal material = same number of mons left on each side).
- **q** is the false-discovery-adjusted p-value over every rule tested for this team (1253 tests). Rules with q > 0.1 are hidden.
- Data: all pilots (scripted 2486, metamon:Abra 94, metamon 30, subproc 28, metamon:Kadabra3 6, metamon:SmallRLGen9Beta 6); fewer than 400 battles with the humanlike pilot metamon:Abra. Opponent policies: scripted 2491, metamon:Abra 34, subproc 28, foulplay 27, metamon 26, metamon:SmallRLGen9Beta 26, metamon:Kakuna 18.
- `pokelab plan --vs "six species"` answers for one opponent team from this plan.