#!/usr/bin/env node
// Put the updater public key into tauri.conf.json.
// Usage: node scripts/set-pubkey.mjs <file.pub>
import { readFileSync, writeFileSync } from "node:fs";
const pub = readFileSync(process.argv[2], "utf8").trim();
const p = "src-tauri/tauri.conf.json";
const c = JSON.parse(readFileSync(p, "utf8"));
c.plugins.updater.pubkey = pub;
writeFileSync(p, JSON.stringify(c, null, 2) + "\n");
console.log("updater public key set");
