// Ask the installed Showdown simulator what a format really is.
// Usage: node format_info.js <ps_root> <formatid|--list>
// Prints one JSON object to stdout. Used by pokelab/showdown.py.
//
// Why this exists: v13 inferred mechanics from the gen number (gen6 => Mega,
// ...). That broke with Champions formats (gen 9 dex, Megas, no Tera). The
// simulator is the only authority, so we ask it.
'use strict';
const path = require('path');
const psRoot = path.resolve(process.argv[2]);
const arg = process.argv[3];
const {Dex, TeamValidator} = require(path.join(psRoot, 'dist', 'sim'));

function blankSet(dex, species, item) {
  const sp = dex.species.get(species);
  // 1 HP EV: the validator nags about all-zero spreads ("did you forget?").
  const stats = {hp: 1, atk: 0, def: 0, spa: 0, spd: 0, spe: 0};
  return {
    name: '', species: sp.name, item, ability: sp.abilities[0] || '',
    moves: ['protect'], nature: 'Hardy', evs: {...stats},
    ivs: {hp: 31, atk: 31, def: 31, spa: 31, spd: 31, spe: 31},
    level: 100, gender: '', teraType: sp.types[0],
  };
}

// An item-gated mechanic is "available" when at least one enabling item is
// legal on at least one holder. We only look at problems that mention the
// legality of the item/species, so EV/stat-point nags do not count.
function anyLegal(dex, validator, items, holdersOf) {
  for (const it of items) {
    for (const sp of holdersOf(it)) {
      let probs;
      try { probs = validator.validateSet(blankSet(dex, sp, it.name), {}); }
      catch (e) { continue; }
      const relevant = (probs || []).filter(p => !/\bEVs?\b|Stat Points|forget|Nature/i.test(p));
      if (!relevant.length) return {item: it.name, species: dex.species.get(sp).name, ability: dex.species.get(sp).abilities[0] || ''};
    }
  }
  return null;
}

function info(formatid) {
  const fmt = Dex.formats.get(formatid);
  if (!fmt.exists) return {id: formatid, exists: false};
  const dex = Dex.forFormat(fmt);
  const rt = Dex.formats.getRuleTable(fmt);
  const validator = TeamValidator.get(fmt.id);
  const gen = dex.gen;
  const mechanics = {};

  // Tera: the format's own battle actions decide (Champions returns null).
  let teraEngine = gen >= 9;
  try {
    const fn = dex.data.Scripts && dex.data.Scripts.actions && dex.data.Scripts.actions.canTerastallize;
    if (fn && fn.toString().replace(/\s+/g, '').includes('returnnull')) teraEngine = false;
  } catch (e) { /* keep default */ }
  mechanics.tera = teraEngine && !rt.has('terastalclause');

  const megaStones = dex.items.all().filter(i => i.megaStone);
  const megaHolder = it => Object.keys(it.megaStone || {});
  const megaLegal = megaStones.length ? anyLegal(dex, validator, megaStones, megaHolder) : null;
  mechanics.mega = !!megaLegal;
  mechanics.mega_example = megaLegal;   // {item, species, ability} or null

  const zCrystals = dex.items.all().filter(i => i.zMove === true && i.zMoveType === 'Normal');
  mechanics.zmove = gen >= 7 && !!(zCrystals.length && anyLegal(dex, validator, zCrystals, () => ['Snorlax']));
  // BDSP formats are gen 8 but the games have no Dynamax.
  mechanics.dynamax = gen === 8 && !rt.has('dynamaxclause') && !String(fmt.mod).includes('bdsp');

  return {
    id: fmt.id, name: fmt.name, exists: true, gen, mod: fmt.mod,
    gameType: fmt.gameType, team: fmt.team || null,
    searchShow: fmt.searchShow !== false, challengeShow: fmt.challengeShow !== false,
    mechanics,
  };
}

if (arg === '--list') {
  const out = Dex.formats.all()
    .filter(f => f.exists && f.effectType === 'Format' && f.challengeShow !== false)
    .map(f => ({id: f.id, name: f.name, mod: f.mod, gameType: f.gameType,
                team: f.team || null, section: f.section || ''}));
  process.stdout.write(JSON.stringify(out));
} else {
  process.stdout.write(JSON.stringify(info(arg)));
}
