// Dump species + moves of one Showdown mod as plain JSON (Showdown data shape).
// Usage: node dump_dex.js <ps_root> <formatid>
// Used to teach engines with their own frozen dex (Metamon) about species
// and moves that only exist in newer formats, e.g. Champions' new Megas.
'use strict';
const path = require('path');
const {Dex} = require(path.join(path.resolve(process.argv[2]), 'dist', 'sim'));
const fmt = Dex.formats.get(process.argv[3]);
const dex = Dex.forFormat(fmt);
const SPECIES_KEYS = ['num', 'name', 'baseSpecies', 'forme', 'types', 'baseStats', 'abilities',
  'heightm', 'weightkg', 'color', 'eggGroups', 'prevo', 'evos', 'otherFormes', 'formeOrder',
  'requiredItem', 'requiredItems', 'requiredAbility', 'requiredMove', 'battleOnly',
  'changesFrom', 'gender', 'genderRatio', 'tier', 'isNonstandard', 'canGigantamax'];
const MOVE_KEYS = ['num', 'name', 'accuracy', 'basePower', 'category', 'pp', 'priority',
  'flags', 'target', 'type', 'secondary', 'secondaries', 'self', 'drain', 'recoil', 'heal',
  'boosts', 'status', 'volatileStatus', 'sideCondition', 'weather', 'terrain', 'multihit',
  'critRatio', 'willCrit', 'selfSwitch', 'forceSwitch', 'ignoreAbility', 'isZ', 'isMax',
  'zMove', 'maxMove', 'contestType', 'isNonstandard', 'hasCrashDamage', 'mindBlownRecoil',
  'struggleRecoil', 'ohko', 'thawsTarget', 'overrideOffensiveStat', 'overrideDefensiveStat'];
const pick = (o, keys) => { const r = {}; for (const k of keys) if (o[k] !== undefined && typeof o[k] !== 'function') r[k] = o[k]; return r; };
const out = {format: fmt.id, mod: fmt.mod, pokedex: {}, moves: {}};
for (const s of dex.species.all()) if (s.exists) out.pokedex[s.id] = pick(s, SPECIES_KEYS);
for (const m of dex.moves.all()) if (m.exists) out.moves[m.id] = pick(m, MOVE_KEYS);
process.stdout.write(JSON.stringify(out));
