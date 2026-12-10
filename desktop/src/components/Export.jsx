/**
 * Share and export a team: Showdown text, PokéPaste link, a picture of the team,
 * and a printable entry guide for typing the team into the game (Pokémon
 * Champions uses Stat Points, which is what its sets store).
 */
import { useState } from "react";
import { ClipboardCopy, FileText, Image as ImageIcon, Link2, Printer } from "lucide-react";
import { api, openPath } from "../lib/api.js";
import { iconNum, toID, useIcons } from "../lib/dex.js";
import { useApp } from "../state/store.jsx";
import { Button } from "./ui.jsx";

const STATS = [["hp", "HP"], ["atk", "Atk"], ["def", "Def"], ["spa", "SpA"], ["spd", "SpD"], ["spe", "Spe"]];

function loadImage(src) {
  return new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = src; });
}

/** Spread as text: "252 Atk / 4 Def / 252 Spe" (or Stat Points in Champions). */
export function spreadText(evs, champions) {
  const parts = STATS.filter(([k]) => (evs || {})[k]).map(([k, l]) => `${evs[k]} ${l}`);
  return parts.length ? parts.join(" / ") + (champions ? " (Stat Points)" : " EVs") : "";
}

/** A 1200×675 PNG of the team (pixel icons, items, moves), for sharing. */
async function teamPicture({ sets, name, format, archetype, icons }) {
  const W = 1200, H = 675, c = document.createElement("canvas");
  c.width = W; c.height = H;
  const g = c.getContext("2d");
  g.imageSmoothingEnabled = false;
  g.fillStyle = "#14161a"; g.fillRect(0, 0, W, H);
  g.fillStyle = "#f4f4f5"; g.font = "600 40px system-ui, sans-serif";
  g.fillText(name || "My team", 48, 76);
  g.fillStyle = "#a1a1aa"; g.font = "400 22px system-ui, sans-serif";
  g.fillText([archetype, format].filter(Boolean).join(" · "), 48, 112);
  const sheet = icons.sheet ? await loadImage(icons.sheet).catch(() => null) : null;
  const items = icons.itemSheet ? await loadImage(icons.itemSheet).catch(() => null) : null;
  const cw = 352, ch = 236, gx = 48, gy = 140, gap = 24;
  sets.slice(0, 6).forEach((s, i) => {
    const x = gx + (i % 3) * (cw + gap), y = gy + Math.floor(i / 3) * (ch + gap);
    g.fillStyle = "#1f2228"; g.beginPath(); g.roundRect(x, y, cw, ch, 14); g.fill();
    if (sheet) {
      const n = iconNum(icons.species || {}, s.species);
      g.drawImage(sheet, (n % 12) * 40, Math.floor(n / 12) * 30, 40, 30, x + 14, y + 10, 80, 60);
    }
    g.fillStyle = "#f4f4f5"; g.font = "600 24px system-ui, sans-serif";
    g.fillText(s.species, x + 104, y + 44, cw - 120);
    g.fillStyle = "#a1a1aa"; g.font = "400 17px system-ui, sans-serif";
    if (s.item) {
      if (items) {
        const k = (icons.items || {})[toID(s.item)] ?? 0;
        g.drawImage(items, (k % 16) * 24, Math.floor(k / 16) * 24, 24, 24, x + 104, y + 54, 24, 24);
      }
      g.fillText(s.item, x + 132, y + 72, cw - 148);
    }
    g.fillText([s.ability, s.teraType ? `Tera ${s.teraType}` : null, s.nature].filter(Boolean).join(" · "), x + 18, y + 104, cw - 36);
    g.fillStyle = "#e4e4e7"; g.font = "400 19px system-ui, sans-serif";
    (s.moves || []).slice(0, 4).forEach((m, j) => g.fillText(`• ${m}`, x + 18 + (j % 2) * 168, y + 144 + Math.floor(j / 2) * 32, 160));
  });
  g.fillStyle = "#71717a"; g.font = "400 16px system-ui, sans-serif";
  g.fillText("Made with PokéLab", W - 200, H - 22);
  return c;
}

/** Printable HTML: one block per Pokémon, fields in the order the game asks for them. */
function entryGuide({ sets, name, format, champions }) {
  const esc = (x) => String(x ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
  const row = (k, v) => (v ? `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>` : "");
  const blocks = sets.map((s, i) => {
    const evs = s.evs || {};
    const sp = STATS.map(([k, l]) => `<td><b>${evs[k] || 0}</b><br><small>${l}</small></td>`).join("");
    return `<section><h2>${i + 1}. ${esc(s.species)}</h2><table>
      ${row("Item", s.item)}${row("Ability", s.ability)}${row("Nature", s.nature)}${row("Tera type", s.teraType)}
      ${row("Moves", (s.moves || []).join(" · "))}${s.level && s.level !== 50 && s.level !== 100 ? row("Level", s.level) : ""}
      </table><p class="lbl">${champions ? "Stat Points (32 max per stat, 66 in total)" : "EVs (IVs 31 unless noted)"}</p>
      <table class="sp"><tr>${sp}</tr></table></section>`;
  }).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(name)} entry guide</title><style>
    body{font:14px system-ui,sans-serif;color:#111;margin:24px}h1{font-size:22px;margin:0}p.sub{color:#555;margin:4px 0 18px}
    .grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}section{border:1px solid #ccc;border-radius:8px;padding:10px 14px;break-inside:avoid}
    h2{font-size:16px;margin:0 0 6px}table{border-collapse:collapse;width:100%}th{text-align:left;color:#555;font-weight:500;width:90px;padding:2px 0}
    td{padding:2px 0}.sp td{text-align:center;border:1px solid #ddd;padding:4px}.lbl{margin:8px 0 4px;color:#555;font-size:12px}
    @media print{body{margin:10mm}}</style></head><body>
    <h1>${esc(name)}</h1><p class="sub">${esc(format)} · entry guide: enter each Pokémon in this order${champions ? " in Pokémon Champions" : ""}.</p>
    <div class="grid">${blocks}</div></body></html>`;
}

function printHtml(html) {
  const f = document.createElement("iframe");
  f.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
  document.body.appendChild(f);
  f.onload = () => { try { f.contentWindow.focus(); f.contentWindow.print(); } finally { setTimeout(() => f.remove(), 60000); } };
  f.srcdoc = html;
}

/** The export buttons for one team. `text` is the Showdown export. */
export function ExportPanel({ sets, text, name, format, formatId, archetype }) {
  const { toast } = useApp();
  const icons = useIcons();
  const [busy, setBusy] = useState(null);
  const clean = (sets || []).filter((s) => s && s.species);
  const champions = /champions/i.test(formatId || format || "");
  const file = (name || "team").replace(/[^\w .()-]/g, "_").slice(0, 60);
  const run = (k, f) => async () => {
    setBusy(k);
    try { await f(); } catch (e) { toast(`${e?.message || e}`, "negative", 8000); } finally { setBusy(null); }
  };
  const copyText = run("copy", async () => {
    await navigator.clipboard.writeText(text);
    toast("Copied in Showdown's format: paste it into Showdown's teambuilder (Import from text)", "positive", 6000);
  });
  const paste = run("paste", async () => {
    const r = await api("POST", "/api/export/pokepaste", { text, title: name || "", notes: [archetype, format].filter(Boolean).join(" · ") });
    try { await navigator.clipboard.writeText(r.url); } catch { /* still shown */ }
    toast(`Uploaded to PokéPaste and copied the link: ${r.url}`, "positive", 10000);
  });
  const picture = run("pic", async () => {
    const c = await teamPicture({ sets: clean, name, format, archetype, icons });
    const blob = await new Promise((r) => c.toBlob(r, "image/png"));
    let copied = false;
    try { await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]); copied = true; } catch { /* not supported */ }
    const r = await api("POST", "/api/export/save", { name: `${file}.png`, base64: c.toDataURL("image/png") });
    toast(`${copied ? "Picture copied, and s" : "S"}aved to the exports folder`, "positive", 6000);
    openPath(r.folder).catch(() => {});
  });
  const guide = run("guide", async () => printHtml(entryGuide({ sets: clean, name: name || "My team", format, champions })));
  return (
    <div className="exportpanel">
      <Button icon={ClipboardCopy} disabled={!!busy} onClick={copyText}>Copy for Showdown</Button>
      <Button icon={Link2} disabled={!!busy} onClick={paste} title="Uploads the team to pokepast.es and copies the link (the only time PokéLab sends a team anywhere)">{busy === "paste" ? "Uploading…" : "Upload to PokéPaste"}</Button>
      <Button icon={ImageIcon} disabled={!!busy || !clean.length} onClick={picture}>Team picture</Button>
      <Button icon={champions ? Printer : FileText} disabled={!!busy || !clean.length} onClick={guide} title="Print it, or choose Save as PDF in the print dialog">
        {champions ? "Champions entry guide" : "Entry guide"}
      </Button>
    </div>
  );
}

export { printHtml };
