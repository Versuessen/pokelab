#!/usr/bin/env node
// Download the pinned uv release for this platform into src-tauri/binaries/
// with Tauri's sidecar naming (pokelab-uv-<target-triple>[.exe]). Used by CI.
import { execSync } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const UV_VERSION = "0.11.32";
const here = dirname(fileURLToPath(import.meta.url));
const bin = resolve(here, "..", "src-tauri", "binaries");
const triple = execSync("rustc -vV").toString().match(/host: (\S+)/)[1];
const win = triple.includes("windows");
const dest = join(bin, `pokelab-uv-${triple}${win ? ".exe" : ""}`);
if (existsSync(dest)) { console.log(`have ${dest}`); process.exit(0); }
mkdirSync(bin, { recursive: true });
const asset = win ? `uv-${triple}.zip` : `uv-${triple}.tar.gz`;
const url = `https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/${asset}`;
console.log(`downloading ${url}`);
const res = await fetch(url);
if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
const tmp = join(bin, asset);
writeFileSync(tmp, Buffer.from(await res.arrayBuffer()));
const x = join(bin, "x");
rmSync(x, { recursive: true, force: true });
mkdirSync(x);
// Windows 10+ ships bsdtar as System32\tar.exe, which reads zip files (PowerShell's
// Expand-Archive breaks on some runner images; Git Bash's GNU tar can't read zip).
if (win) execSync(`"${process.env.SystemRoot || "C:\\Windows"}\\System32\\tar.exe" -xf "${tmp}" -C "${x}"`);
else execSync(`tar -xzf "${tmp}" -C "${x}"`);
const inner = win ? join(x, "uv.exe") : join(x, `uv-${triple}`, "uv");
renameSync(inner, dest);
if (!win) chmodSync(dest, 0o755);
rmSync(x, { recursive: true, force: true });
rmSync(tmp, { force: true });
console.log(`uv ${UV_VERSION} -> ${dest}`);
