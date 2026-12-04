#!/usr/bin/env node
// Copy the PokeLab backend (Python package + what it needs at run time) into
// src-tauri/backend/, which Tauri bundles as a resource. The app copies it into
// the user's data folder on first start and after each update.
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "..", "..");
const out = resolve(here, "..", "src-tauri", "backend");
const version = JSON.parse(readFileSync(resolve(here, "..", "src-tauri", "tauri.conf.json"), "utf8")).version;

const ITEMS = [
  "pokelab", "pokelab.py", "requirements.txt", "setup", "scripts", "docs",
  "config/default.yaml", "config/pools", "config/constraints", "teams/mine",
  "README.md", "LICENSE",
];
const SKIP = /(__pycache__|node_modules|\.pyc$|\.pytest_cache|docs[\\/]acceptance)/;

rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
for (const item of ITEMS) {
  const src = join(repo, item);
  if (!existsSync(src)) { console.warn(`skip missing ${item}`); continue; }
  cpSync(src, join(out, item), { recursive: true, filter: (p) => !SKIP.test(p) });
}
writeFileSync(join(out, "VERSION"), version + "\n");
console.log(`staged backend ${version} into ${out}`);
