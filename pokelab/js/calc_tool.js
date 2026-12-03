// Damage-calc matchup matrices via @smogon/calc. One JSON request per stdin
// line, one JSON reply per line (long-lived, like teams_tool.js).
//
// Request: {"op":"matrix","champions":false,"level":100,"team":[sets],"threats":[sets]}
// Reply:   {"atk":[[pct_max ...]], "atk_min":[[...]], "def":[[...]], "spe_team":[...],
//           "spe_threats":[...], "errors":[...]}
//   atk[i][j]  = best max-roll % our mon i deals to threat j (any of its moves)
//   atk_min    = the min roll of that same move
//   def[i][j]  = best max-roll % threat j deals to our mon i
// Champions sets use Stat Points (1 SP = 4 EVs for the first, 8 after) at level 50.
'use strict';
const readline = require('readline');
const C = require('@smogon/calc');
const gen = C.Generations.get(9);

const STATS = ['hp', 'atk', 'def', 'spa', 'spd', 'spe'];
function evsOf(set, champions) {
  const out = {};
  for (const k of STATS) {
    const v = (set.evs || {})[k] || 0;
    out[k] = champions ? (v > 0 ? Math.min(252, 4 + 8 * (v - 1)) : 0) : v;
  }
  return out;
}
function mon(set, champions, level) {
  return new C.Pokemon(gen, set.species, {
    level: set.level || level, item: set.item || undefined, ability: set.ability || undefined,
    nature: set.nature || 'Serious', evs: evsOf(set, champions), ivs: set.ivs || undefined,
    teraType: undefined,
  });
}
function speed(p) {
  let s = p.stats.spe;
  if (p.item === 'Choice Scarf') s = Math.floor(s * 1.5);
  return s;
}
function best(att, def, moves, errors) {
  let hi = 0, lo = 0;
  for (const mv of moves || []) {
    try {
      const m = new C.Move(gen, mv);
      if (m.category === 'Status') continue;
      const r = C.calculate(gen, att, def, m);
      const range = r.range();
      const hp = def.maxHP();
      const mx = 100 * (Array.isArray(range) ? range[1] : range) / hp;
      const mn = 100 * (Array.isArray(range) ? range[0] : range) / hp;
      if (mx > hi) { hi = mx; lo = mn; }
    } catch (e) { errors.add(String(mv)); }
  }
  return [hi, lo];
}
function matrix(req) {
  const champions = !!req.champions, level = req.level || (champions ? 50 : 100);
  const errors = new Set();
  const team = [], threats = [];
  for (const s of req.team) { try { team.push([s, mon(s, champions, level)]); } catch (e) { team.push([s, null]); errors.add(s.species); } }
  for (const s of req.threats) { try { threats.push([s, mon(s, champions, level)]); } catch (e) { threats.push([s, null]); errors.add(s.species); } }
  const atk = [], atkMin = [], def = [];
  for (const [ts, tp] of team) {
    const a = [], amn = [], d = [];
    for (const [hs, hp] of threats) {
      if (!tp || !hp) { a.push(0); amn.push(0); d.push(0); continue; }
      const [mx, mn] = best(tp, hp, ts.moves, errors);
      a.push(mx); amn.push(mn);
      d.push(best(hp, tp, hs.moves, errors)[0]);
    }
    atk.push(a); atkMin.push(amn); def.push(d);
  }
  return {atk, atk_min: atkMin, def, spe_team: team.map(([, p]) => p ? speed(p) : 0),
    spe_threats: threats.map(([, p]) => p ? speed(p) : 0), errors: [...errors]};
}
function stats(req) {
  const champions = !!req.champions, level = req.level || (champions ? 50 : 100);
  return {stats: req.sets.map(s => { try { const p = mon(s, champions, level); return {...p.stats, spe_eff: speed(p)}; } catch (e) { return null; } })};
}
const rl = readline.createInterface({input: process.stdin});
rl.on('line', line => {
  let out;
  try {
    const req = JSON.parse(line);
    out = req.op === 'matrix' ? matrix(req) : req.op === 'stats' ? stats(req) : {error: 'unknown op'};
  } catch (e) { out = {error: String(e && e.stack || e).slice(0, 400)}; }
  process.stdout.write(JSON.stringify(out) + '\n');
});
