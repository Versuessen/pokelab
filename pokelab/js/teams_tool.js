// Long-lived team helper: one JSON request per stdin line, one JSON reply per
// stdout line. Spawning `pokemon-showdown validate-team` per team costs ~1 s of
// node startup; synthesizing and validating hundreds of teams needs this.
//
// Usage: node teams_tool.js <ps_root>
// Requests:
//   {"op":"import","text":"<export>"}                     -> {"sets":[...]}
//   {"op":"export","sets":[...]}                          -> {"text":"..."}
//   {"op":"pack","sets":[...]}                            -> {"packed":"..."}
//   {"op":"validate","format":"gen9ou","sets":[...]}      -> {"problems":[...]|null}
//   {"op":"names","format":"gen9ou","kind":"items","ids":[...]} -> {"names":{id:name}}
//   {"op":"species","format":"gen9ou","names":[...]}     -> {"species":{name:{...}}}
'use strict';
const path = require('path');
const readline = require('readline');
const psRoot = path.resolve(process.argv[2]);
const {Dex, Teams, TeamValidator} = require(path.join(psRoot, 'dist', 'sim'));

const validators = new Map();
function validator(fmt) {
  if (!validators.has(fmt)) validators.set(fmt, TeamValidator.get(fmt));
  return validators.get(fmt);
}
const dexOf = fmt => Dex.forFormat(Dex.formats.get(fmt || 'gen9ou'));

function names(fmt, kind, ids) {
  const dex = dexOf(fmt);
  const table = {items: dex.items, moves: dex.moves, abilities: dex.abilities,
    species: dex.species, natures: dex.natures, types: dex.types}[kind];
  const out = {};
  for (const id of ids) {
    const e = table.get(id);
    out[id] = e && e.exists ? e.name : null;
  }
  return out;
}

function species(fmt, list) {
  const dex = dexOf(fmt);
  const out = {};
  for (const n of list) {
    const s = dex.species.get(n);
    if (!s.exists) { out[n] = null; continue; }
    out[n] = {name: s.name, id: s.id, baseSpecies: s.baseSpecies, types: s.types,
      baseStats: s.baseStats, abilities: s.abilities, tier: s.tier,
      requiredItem: s.requiredItem || null, isNonstandard: s.isNonstandard || null};
  }
  return out;
}

function moves(fmt, list) {
  const dex = dexOf(fmt);
  const out = {};
  for (const n of list) {
    const m = dex.moves.get(n);
    out[n] = m.exists ? {name: m.name, id: m.id, category: m.category, basePower: m.basePower,
      type: m.type, priority: m.priority, flags: m.flags, target: m.target, heal: !!(m.heal || m.flags.heal),
      sideCondition: m.sideCondition || null, weather: m.weather || null,
      selfSwitch: !!m.selfSwitch, boosts: m.boosts || null,
      selfBoost: (m.self && m.self.boosts) || null, forceSwitch: !!m.forceSwitch,
      status: m.status || null} : null;
  }
  return out;
}

// JSON sets from other tools (e.g. the pkmn teams API) omit default stats:
// "ivs": {"atk": 0} means the other five are 31. Showdown's validator reads a
// missing IV as not-perfect, so fill defaults before validating or packing.
const STATS = ['hp', 'atk', 'def', 'spa', 'spd', 'spe'];
function fill(sets) {
  return (sets || []).map(s => {
    const ivs = {}, evs = {};
    for (const k of STATS) {
      ivs[k] = s.ivs && s.ivs[k] !== undefined ? s.ivs[k] : 31;
      evs[k] = s.evs && s.evs[k] !== undefined ? s.evs[k] : 0;
    }
    return Object.assign({name: '', gender: '', moves: []}, s, {ivs, evs});
  });
}

function handle(req) {
  switch (req.op) {
  case 'import': return {sets: Teams.import(req.text) || []};
  case 'export': return {text: Teams.export(fill(req.sets))};
  case 'pack': return {packed: Teams.pack(fill(req.sets))};
  case 'fill': return {sets: fill(req.sets)};
  case 'validate': {
    const sets = req.sets ? fill(req.sets) : Teams.import(req.text);
    return {problems: validator(req.format).validateTeam(sets)};
  }
  case 'names': return {names: names(req.format, req.kind, req.ids || [])};
  case 'species': return {species: species(req.format, req.names || [])};
  case 'moves': return {moves: moves(req.format, req.names || [])};
  case 'rules': {
    const rt = Dex.formats.getRuleTable(Dex.formats.get(req.format));
    return {rules: [...rt.keys()]};
  }
  default: return {error: `unknown op ${req.op}`};
  }
}

const rl = readline.createInterface({input: process.stdin});
rl.on('line', line => {
  let reply;
  try { reply = handle(JSON.parse(line)); }
  catch (e) { reply = {error: String(e && e.stack || e).slice(0, 500)}; }
  process.stdout.write(JSON.stringify(reply) + '\n');
});
