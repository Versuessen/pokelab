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

// Facts the team namer needs: the forme a set battles as (a Mega Stone turns
// Kangaskhan into Kangaskhan-Mega with Parental Bond), its types and stats,
// and what each move does.
let _learners = null;
function learners(dex) {
  // How many species can learn each move: 1-3 means a signature move.
  if (_learners) return _learners;
  _learners = {abilities: {}};
  for (const sp of Dex.species.all()) {
    if (sp.isCosmeticForme) continue;
    for (const k in sp.abilities) {
      const a = sp.abilities[k];
      _learners.abilities[a] = (_learners.abilities[a] || 0) + 1;
    }
    if (sp.battleOnly) continue;
    const ls = Dex.species.getLearnsetData(sp.id);
    if (!ls || !ls.learnset) continue;
    for (const id in ls.learnset) _learners[id] = (_learners[id] || 0) + 1;
  }
  return _learners;
}

function namefacts(fmt, sets) {
  const dex = dexOf(fmt);
  const lc = learners(dex);
  return (sets || []).map(set => {
    let sp = dex.species.get(set.species);
    if (!sp.exists) return null;
    const item = dex.items.get(set.item || '');
    let mega = false;
    let ability = dex.abilities.get(set.ability || '').name || set.ability || '';
    const ms = item.exists && item.megaStone;
    const target = ms && (typeof ms === 'string' ? ms : ms[sp.baseSpecies] || ms[sp.name]);
    if (target) {
      const m = dex.species.get(target);
      if (m.exists) { sp = m; mega = true; ability = m.abilities['0'] || ability; }
    }
    const mv = {};
    for (const n of set.moves || []) {
      const m = dex.moves.get(n);
      if (m.exists) mv[m.id] = {name: m.name, category: m.category, basePower: m.basePower,
        type: m.type, priority: m.priority, target: m.target, selfSwitch: !!m.selfSwitch,
        boosts: m.boosts || null, selfBoost: (m.self && m.self.boosts) || null,
        heal: !!(m.heal || m.flags.heal), weather: m.weather || null, terrain: m.terrain || null,
        sideCondition: m.sideCondition || null, pseudoWeather: m.pseudoWeather || null,
        learners: lc[m.id] || 0};
    }
    return {species: sp.name, baseSpecies: sp.baseSpecies, mega, types: sp.types,
      abilityHolders: lc.abilities[ability] || 0,
      minSpeed: (set.ivs && set.ivs.spe === 0) ||
        (!!dex.natures.get(set.nature || '').minus && dex.natures.get(set.nature || '').minus === 'spe' &&
         !((set.evs || {}).spe)),
      baseStats: sp.baseStats, ability, item: item.exists ? item.name : (set.item || ''),
      moves: mv};
  });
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


// ------------------------------------------------------------------ app data
// Everything the desktop app's team builder needs, straight from the simulator,
// so new formats (e.g. a new Champions regulation) need no code change here.
const {Battle} = require(path.join(psRoot, 'dist', 'sim', 'battle'));

function formatMeta(f) {
  let rt, dex;
  try { rt = Dex.formats.getRuleTable(f); dex = Dex.forFormat(f); } catch (e) { return null; }
  const gameType = f.gameType || 'singles';
  return {
    id: f.id, name: f.name, section: f.section || '', column: f.column || 0,
    mod: f.mod, gen: dex.gen, gameType,
    random: !!f.team, searchShow: f.searchShow !== false, challengeShow: f.challengeShow !== false,
    tournamentShow: f.tournamentShow !== false, rated: f.rated !== false,
    bestOf: !!rt.valueRules.get('bestof'),
    minTeamSize: rt.minTeamSize || 1, maxTeamSize: rt.maxTeamSize,
    pickedTeamSize: rt.pickedTeamSize || null,
    maxLevel: rt.maxLevel, defaultLevel: rt.defaultLevel || null,
    adjustLevel: rt.adjustLevel || rt.adjustLevelDown || null,
    evLimit: rt.evLimit,
    statSystem: String(dex.currentMod).startsWith('champions') ? 'statpoints' : (dex.gen <= 2 ? 'dvs' : 'evs'),
    perStatMax: String(dex.currentMod).startsWith('champions') ? 32 : 252,
    tera: dex.gen >= 9 && !rt.has('terastalclause') && !String(dex.currentMod).startsWith('champions'),
    openTeamSheets: rt.has('openteamsheets') || rt.has('forceopenteamsheets'),
    itemClause: [...rt.keys()].some(k => k.startsWith('itemclause')),
    speciesClause: rt.has('speciesclause'),
  };
}

function formatList() {
  return Dex.formats.all()
    .filter(f => f.exists && f.effectType === 'Format')
    .map(formatMeta).filter(Boolean);
}

function blank(sp, level) {
  return {name: sp.name, species: sp.name, item: '', ability: '', moves: [], nature: 'Serious',
    evs: {hp: 0, atk: 0, def: 0, spa: 0, spd: 0, spe: 0},
    ivs: {hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31}, level: level || 100};
}

const poolCache = new Map();
function pool(formatid) {
  if (poolCache.has(formatid)) return poolCache.get(formatid);
  const f = Dex.formats.get(formatid);
  const dex = Dex.forFormat(f);
  const v = validator(f.id);
  const species = [];
  for (const sp of dex.species.all()) {
    if (!sp.exists || sp.battleOnly || sp.isNonstandard === 'Custom') continue;
    let prob;
    try { prob = v.checkSpecies(blank(sp), sp, sp, {}); } catch (e) { prob = String(e); }
    if (prob) continue;
    // The species must be obtainable in this format's game (checkSpecies leaves
    // some "Past"/"Unobtainable" cases to the full validation).
    if (sp.isNonstandard && v.ruleTable.check('pokemontag:' + toID(sp.isNonstandard))) continue;
    species.push({id: sp.id, name: sp.name, num: sp.num, baseSpecies: sp.baseSpecies,
      forme: sp.forme || '', types: sp.types, baseStats: sp.baseStats, abilities: sp.abilities,
      tier: sp.tier, requiredItem: sp.requiredItem || (sp.requiredItems && sp.requiredItems[0]) || null,
      otherFormes: sp.otherFormes || null, weightkg: sp.weightkg});
  }
  const items = [];
  for (const it of dex.items.all()) {
    if (!it.exists || (it.isNonstandard && it.isNonstandard !== 'Unobtainable')) continue;
    let prob;
    try { prob = v.checkItem({name: 'x'}, it, {}); } catch (e) { prob = String(e); }
    if (prob) continue;
    items.push({id: it.id, name: it.name, spritenum: it.spritenum || 0,
      megaStone: it.megaStone ? Object.keys(it.megaStone) : null, desc: it.shortDesc || it.desc || ''});
  }
  const abilities = {};
  for (const a of dex.abilities.all()) {
    if (!a.exists || a.id === 'noability') continue;
    abilities[a.id] = {name: a.name, desc: a.shortDesc || a.desc || '',
      banned: !!v.ruleTable.check('ability:' + a.id)};
  }
  const natures = dex.natures.all().map(n => ({name: n.name, plus: n.plus || null, minus: n.minus || null}));
  const out = {format: formatMeta(f), species, items, abilities, natures,
    types: dex.types.all().filter(t => t.exists && !t.isNonstandard).map(t => t.name)};
  poolCache.set(formatid, out);
  return out;
}

const toID = s => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');

function movepool(formatid, speciesName) {
  const f = Dex.formats.get(formatid);
  const dex = Dex.forFormat(f);
  const v = validator(f.id);
  const sp = dex.species.get(speciesName);
  if (!sp.exists) return [];
  const natdex = v.ruleTable.has('standardnatdex');
  let ids;
  try { ids = [...dex.species.getMovePool(sp.id, natdex)]; } catch (e) { ids = []; }
  const out = [];
  for (const id of ids) {
    const m = dex.moves.get(id);
    if (!m.exists || m.isZ || m.isMax) continue;
    if (m.isNonstandard && !natdex) continue;
    if (v.checkMove({name: 'x'}, m, {})) continue;
    out.push({id: m.id, name: m.name, type: m.type, category: m.category, basePower: m.basePower,
      accuracy: m.accuracy, priority: m.priority, pp: m.pp, target: m.target, desc: m.shortDesc || ''});
  }
  out.sort((a, b) => a.name.localeCompare(b.name));
  return out;
}

// Final stats exactly as the simulator computes them (Champions has its own formula).
function stats(formatid, sets) {
  const f = Dex.formats.get(formatid);
  const dex = Dex.forFormat(f);
  const rt = Dex.formats.getRuleTable(f);
  const ctx = {dex, ruleTable: rt, gen: dex.gen, trunc: dex.trunc.bind(dex),
    format: f};
  const fn = (dex.data.Scripts && dex.data.Scripts.statModify) || Battle.prototype.statModify;
  return fill(sets).map(set => {
    const sp = dex.species.get(set.species);
    if (!sp.exists) return null;
    let level = set.level || 100;
    if (rt.adjustLevel && (level > rt.adjustLevel || level === 100)) level = rt.adjustLevel;
    else if (rt.adjustLevelDown && level > rt.adjustLevelDown) level = rt.adjustLevelDown;
    const s2 = Object.assign({}, set, {level});
    const out = {};
    for (const st of STATS) {
      try { out[st] = fn.call(ctx, sp.baseStats, s2, st); } catch (e) { out[st] = null; }
    }
    if (sp.id === 'shedinja') out.hp = 1;
    return {species: sp.name, level, stats: out};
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
  case 'dexnums': {
    // every species/item id the simulator knows (base dex + Champions mod), for icons
    const sp = {}, it = {}, names = {};
    for (const dex of [Dex, Dex.mod('champions')]) {
      for (const x of dex.species.all()) if (x.exists) { sp[x.id] = x.num; names[x.id] = x.name; }
      for (const x of dex.items.all()) if (x.exists) it[x.id] = x.spritenum || 0;
    }
    return {species: sp, items: it, names};
  }
  case 'unpack': return {sets: Teams.unpack(req.packed) || []};
  case 'formats': return {formats: formatList()};
  case 'format': return {format: formatMeta(Dex.formats.get(req.format))};
  case 'pool': return pool(req.format);
  case 'movepool': return {moves: movepool(req.format, req.species)};
  case 'stats': return {stats: stats(req.format, req.sets || [])};
  case 'namefacts': return {facts: namefacts(req.format, req.sets || [])};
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
