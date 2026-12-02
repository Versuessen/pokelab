"""PokeLab control hub. One window that drives the entire pipeline."""
from __future__ import annotations

import asyncio
import os
import queue
import random
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from .. import config as cfgmod
from .. import db, doctor, meta, report, teams as teamlib
from ..engines import ENGINE_INFO
from ..server import ShowdownServer, free_port, port_open
from ..stats import ci_halfwidth, required_n, wilson
from .theme import Card, Console, Sparkline, apply

TIPS = [
    "A 5-point win-rate difference needs ~1,600 battles per arm to detect. Budget accordingly.",
    "Curated meta teams beat synthesized ones for verdicts. Synthesize for breadth only.",
    "Hold-out teams are never optimized against — if gains don't replicate there, they aren't real.",
    "Scripted agents are free. Use them to shake out plumbing before spending MCTS time.",
    "Battle seeds are recorded but not pre-settable through the server. Runs are auditable, not replayable.",
    "Gen 6/7/8: no engine implements Mega, Z-Moves, or Dynamax. Results there are indicative only.",
    "An idle machine and a busy machine produce different foul-play opponents. Pin your parallelism.",
    "Per-mon contribution scores are associational. Only a paired ablation is causal.",
    "Shard size caps how much work a crash can lose. 25 is a good default.",
    "Great Tusk, Gholdengo, Kingambit and Dragonite are the gen9 OU checks your team must answer.",
]


def human_time(seconds: float) -> str:
    if seconds <= 0 or seconds != seconds or seconds > 86400 * 30:
        return "—"
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s//60}m {s%60:02d}s"
    return f"{s//3600}h {(s%3600)//60:02d}m"


def open_path(path: Path) -> None:
    path = Path(path)
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        webbrowser.open(path.as_uri())


class App(tk.Tk):
    POLL_MS = 120

    def __init__(self, root_dir: Path):
        super().__init__()
        self.root_dir = root_dir
        self.cfg = cfgmod.load()
        self.q: queue.Queue = queue.Queue()
        self.server: ShowdownServer | None = None
        self.runner = None
        self.worker: threading.Thread | None = None
        self.busy = False
        self.run_started = 0.0

        self.title("PokeLab — team testing & optimization")
        self.geometry("1180x780")
        self.minsize(980, 640)
        self.p = apply(self, self.cfg.get("ui.theme", "dark"))

        self._build()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(self.POLL_MS, self._drain)
        self.after(400, self.refresh_doctor)
        self.after(900, self._offer_resume)
        self._bind_keys()
        self.log("PokeLab ready. Setup tab shows what's installed.")

    # ================= plumbing =================
    def log(self, msg) -> None:
        self.q.put(("log", str(msg)))

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.console.write(payload)
                elif kind == "progress":
                    self._on_progress(payload)
                elif kind == "done":
                    self._on_done(payload)
                elif kind == "call":
                    payload()
        except queue.Empty:
            pass
        self.after(self.POLL_MS, self._drain)

    def ui(self, fn) -> None:
        self.q.put(("call", fn))

    def bg(self, fn, *a, name="task", **kw) -> None:
        """Run work off the UI thread with uniform error handling."""
        if self.busy:
            messagebox.showinfo("Busy", "Another task is running. Stop it first.")
            return

        def wrap():
            self.busy = True
            self.ui(lambda: self.status.configure(text=f"● {name} running…"))
            try:
                fn(*a, **kw)
            except Exception as exc:
                self.log(f"!! {name} failed: {exc}")
                self.log(traceback.format_exc(limit=6))
            finally:
                self.busy = False
                self.q.put(("done", name))

        self.worker = threading.Thread(target=wrap, daemon=True)
        self.worker.start()

    def _on_done(self, name: str) -> None:
        self.status.configure(text="● idle")
        self.progress.stop()
        self.btn_run.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        if name in ("batch run", "optimize") and self.cfg.get("ui.sound_on_finish", True):
            try:
                self.bell()
            except Exception:
                pass
        self.refresh_leaderboard()

    def _bind_keys(self) -> None:
        self.bind("<Control-r>", lambda e: self.start_run())
        self.bind("<Control-s>", lambda e: self.stop_run())
        self.bind("<F5>", lambda e: self.refresh_doctor())
        self.bind("<Control-l>", lambda e: self.console.clear())
        self.bind("<Control-q>", lambda e: self.on_close())

    # ================= layout =================
    def _build(self) -> None:
        p = self.p
        top = ttk.Frame(self, padding=(14, 10, 14, 4))
        top.pack(fill="x")
        ttk.Label(top, text="PokeLab", style="Head.TLabel").pack(side="left")
        self.status = ttk.Label(top, text="● idle", style="Muted.TLabel")
        self.status.pack(side="left", padx=14)
        ttk.Button(top, text="Theme", command=self.toggle_theme).pack(side="right")
        ttk.Button(top, text="Diagnostics", command=self.copy_diagnostics).pack(
            side="right", padx=6)
        self.server_dot = ttk.Label(top, text="server: down", style="Bad.TLabel")
        self.server_dot.pack(side="right", padx=12)

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(4, 0))
        self.tab_setup = ttk.Frame(self.nb, padding=14)
        self.tab_teams = ttk.Frame(self.nb, padding=14)
        self.tab_run = ttk.Frame(self.nb, padding=14)
        self.tab_opt = ttk.Frame(self.nb, padding=14)
        self.tab_res = ttk.Frame(self.nb, padding=14)
        self.tab_set = ttk.Frame(self.nb, padding=14)
        for t, n in ((self.tab_setup, "Setup"), (self.tab_teams, "Teams"),
                     (self.tab_run, "Run"), (self.tab_opt, "Optimize"),
                     (self.tab_res, "Results"), (self.tab_set, "Settings")):
            self.nb.add(t, text=n)

        self._build_setup()
        self._build_teams()
        self._build_run()
        self._build_optimize()
        self._build_results()
        self._build_settings()

        bottom = ttk.Frame(self, padding=(10, 6, 10, 4))
        bottom.pack(fill="x")
        ttk.Label(bottom, text="LOG", style="Muted.TLabel",
                  font=("Segoe UI", 8, "bold")).pack(side="left")
        ttk.Button(bottom, text="Clear", command=lambda: self.console.clear()).pack(
            side="right")
        self.auto_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bottom, text="autoscroll", variable=self.auto_var,
                        command=lambda: setattr(self.console, "autoscroll",
                                                self.auto_var.get())).pack(side="right", padx=8)
        self.console = Console(self, p, height=9)
        self.console.pack(fill="both", padx=10, pady=(0, 10))

    # ---------------- Setup tab ----------------
    def _build_setup(self) -> None:
        p = self.p
        f = self.tab_setup
        head = ttk.Frame(f)
        head.pack(fill="x")
        ttk.Label(head, text="Environment", style="Head.TLabel").pack(side="left")
        ttk.Button(head, text="Re-check (F5)", command=self.refresh_doctor).pack(side="right")
        ttk.Button(head, text="Run setup script", style="Accent.TButton",
                   command=self.run_setup_script).pack(side="right", padx=8)

        cols = ("component", "status", "detail")
        self.tree_doc = ttk.Treeview(f, columns=cols, show="headings", height=12)
        for c, w in zip(cols, (230, 90, 640)):
            self.tree_doc.heading(c, text=c.title())
            self.tree_doc.column(c, width=w, anchor="w")
        self.tree_doc.pack(fill="both", expand=True, pady=10)
        self.tree_doc.tag_configure("ok", foreground=p["good"])
        self.tree_doc.tag_configure("bad", foreground=p["bad"])
        self.tree_doc.tag_configure("warn", foreground=p["warn"])
        self.tree_doc.bind("<<TreeviewSelect>>", self._show_fix)

        self.fix_label = ttk.Label(f, text="Select a row to see how to fix it.",
                                   style="Muted.TLabel", wraplength=1000, justify="left")
        self.fix_label.pack(fill="x", pady=(0, 8))

        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Button(row, text="Start server", command=self.start_server).pack(side="left")
        ttk.Button(row, text="Stop server", command=self.stop_server).pack(side="left", padx=6)
        ttk.Button(row, text="Smoke test", command=self.smoke_test).pack(side="left", padx=6)
        ttk.Button(row, text="Calibrate speed", command=self.calibrate).pack(side="left")

    def _show_fix(self, _evt=None) -> None:
        sel = self.tree_doc.selection()
        if not sel:
            return
        fix = self.tree_doc.item(sel[0], "values")
        idx = self.tree_doc.index(sel[0])
        checks = getattr(self, "_checks", [])
        if idx < len(checks) and checks[idx].fix:
            self.fix_label.configure(text=f"Fix: {checks[idx].fix}")
        else:
            self.fix_label.configure(text=f"{fix[0]}: {fix[2]}")

    def refresh_doctor(self) -> None:
        def work():
            checks = doctor.all_checks(self.cfg)
            def paint():
                self._checks = checks
                self.tree_doc.delete(*self.tree_doc.get_children())
                for c in checks:
                    tag = "ok" if c.ok else ("bad" if c.required else "warn")
                    mark = "OK" if c.ok else ("MISSING" if c.required else "optional")
                    self.tree_doc.insert("", "end", values=(c.name, mark, c.detail), tags=(tag,))
                up = port_open(self.cfg.get("server.host"), int(self.cfg.get("server.port")))
                self.server_dot.configure(
                    text=f"server: {'up' if up else 'down'}",
                    style="Good.TLabel" if up else "Bad.TLabel")
                self._sync_engine_options()
            self.ui(paint)
        threading.Thread(target=work, daemon=True).start()

    def run_setup_script(self) -> None:
        script = self.root_dir / "setup" / ("setup.ps1" if os.name == "nt" else "setup.sh")
        if not script.exists():
            messagebox.showerror("Missing", f"{script} not found")
            return
        if not messagebox.askyesno(
                "Run setup",
                f"This will run:\n\n{script}\n\nIt clones Pokemon Showdown, installs "
                "npm and pip dependencies, and can take 10-30 minutes.\n\nProceed?"):
            return

        def work():
            cmd = (["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script)]
                   if os.name == "nt" else ["bash", str(script)])
            self.log(f"running {script.name} …")
            proc = subprocess.Popen(cmd, cwd=str(self.root_dir), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, bufsize=1)
            for line in proc.stdout:
                self.log(line.rstrip())
            proc.wait()
            self.log(f"setup finished (rc={proc.returncode})")
            self.ui(self.refresh_doctor)
        self.bg(work, name="setup")

    # ---------------- Teams tab ----------------
    def _build_teams(self) -> None:
        f = self.tab_teams
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        ttk.Label(bar, text="Teams", style="Head.TLabel").pack(side="left")
        ttk.Button(bar, text="Validate all", command=self.validate_teams).pack(side="right")
        ttk.Button(bar, text="Open folder",
                   command=lambda: open_path(self.root_dir / "teams")).pack(side="right", padx=6)

        imp = Card(f, self.p, "import your team")
        imp.pack(fill="x", pady=10)
        r1 = ttk.Frame(imp, style="Panel.TFrame")
        r1.pack(fill="x")
        ttk.Label(r1, text="Pokepaste URL", style="Panel.TLabel").pack(side="left")
        self.paste_url = ttk.Entry(r1, width=52)
        self.paste_url.pack(side="left", padx=8)
        ttk.Button(r1, text="Fetch", command=self.fetch_paste).pack(side="left")
        ttk.Button(r1, text="Paste from clipboard",
                   command=self.paste_clipboard).pack(side="left", padx=6)
        ttk.Button(r1, text="Load .txt file", command=self.load_team_file).pack(side="left")

        self.team_text = tk.Text(imp, height=10, wrap="none", bd=0,
                                 bg=self.p["panel2"], fg=self.p["fg"],
                                 insertbackground=self.p["fg"],
                                 font=("Consolas", 9), padx=8, pady=6,
                                 highlightthickness=0)
        self.team_text.pack(fill="both", expand=True, pady=8)
        r2 = ttk.Frame(imp, style="Panel.TFrame")
        r2.pack(fill="x")
        ttk.Label(r2, text="Save as version", style="Panel.TLabel").pack(side="left")
        self.team_name = ttk.Entry(r2, width=18)
        self.team_name.insert(0, "v1")
        self.team_name.pack(side="left", padx=8)
        ttk.Button(r2, text="Save as my team", style="Accent.TButton",
                   command=self.save_my_team).pack(side="left")

        lib = Card(f, self.p, "meta team library (opponent gauntlet)")
        lib.pack(fill="both", expand=True)
        r3 = ttk.Frame(lib, style="Panel.TFrame")
        r3.pack(fill="x")
        ttk.Label(r3, text="Generate", style="Panel.TLabel").pack(side="left")
        self.meta_n = tk.IntVar(value=12)
        ttk.Spinbox(r3, from_=1, to=200, textvariable=self.meta_n, width=6).pack(
            side="left", padx=6)
        ttk.Button(r3, text="From usage stats",
                   command=self.gen_meta).pack(side="left")
        ttk.Label(r3, text="  (synthetic = breadth screening; curate real teams for verdicts)",
                  style="Panel.TLabel", foreground=self.p["mut"]).pack(side="left", padx=6)

        cols = ("team", "id", "status", "species")
        self.tree_teams = ttk.Treeview(lib, columns=cols, show="headings", height=9)
        for c, w in zip(cols, (190, 110, 90, 620)):
            self.tree_teams.heading(c, text=c.title())
            self.tree_teams.column(c, width=w, anchor="w")
        self.tree_teams.pack(fill="both", expand=True, pady=8)
        self.tree_teams.tag_configure("ok", foreground=self.p["good"])
        self.tree_teams.tag_configure("bad", foreground=self.p["bad"])

    def fetch_paste(self) -> None:
        url = self.paste_url.get().strip()
        if not url:
            return
        def work():
            txt = teamlib.fetch_pokepaste(url)
            self.ui(lambda: (self.team_text.delete("1.0", "end"),
                             self.team_text.insert("1.0", txt)))
            self.log(f"fetched {len(txt)} chars from {url}")
        self.bg(work, name="fetch paste")

    def paste_clipboard(self) -> None:
        try:
            txt = self.clipboard_get()
            self.team_text.delete("1.0", "end")
            self.team_text.insert("1.0", txt)
            self.log("pasted from clipboard")
        except tk.TclError:
            messagebox.showinfo("Clipboard", "Clipboard is empty or not text.")

    def load_team_file(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Text", "*.txt"), ("All", "*.*")])
        if path:
            self.team_text.delete("1.0", "end")
            self.team_text.insert("1.0", Path(path).read_text(encoding="utf-8"))

    def save_my_team(self) -> None:
        txt = self.team_text.get("1.0", "end").strip()
        if not txt:
            messagebox.showinfo("Empty", "Paste a Showdown export first.")
            return
        fmt = self.fmt_var.get()
        name = self.team_name.get().strip() or "v1"
        dest = self.root_dir / "teams" / "mine" / fmt / f"{name}.txt"
        t = teamlib.team_from_text(txt, name, dest)
        self.cfg.set("teams.mine", str(dest.relative_to(self.root_dir)))
        self.cfg.save()
        self.log(f"saved {t.label} -> {dest}")
        self.my_team_label.configure(text=f"{name}  ({t.team_id})")
        self.validate_teams()

    def gen_meta(self) -> None:
        fmt = self.fmt_var.get()
        dest = self.root_dir / "teams" / "meta" / fmt
        n = int(self.meta_n.get())
        def work():
            meta.build_library(fmt, n, dest, seed=int(self.cfg.get("seed", 7)), log=self.log)
            self.cfg.set("teams.meta_dir", str(dest.relative_to(self.root_dir)))
            self.cfg.save()
            self.ui(self.validate_teams)
        self.bg(work, name="generate meta teams")

    def validate_teams(self) -> None:
        fmt = self.fmt_var.get()
        ps_root = self.cfg.path_of("server.ps_root")
        mine_p = self.cfg.path_of("teams.mine")
        meta_dir = self.root_dir / "teams" / "meta" / fmt

        def work():
            pool = []
            if mine_p.exists() and mine_p.is_file():
                pool.append(teamlib.load_team(mine_p, "mine"))
            pool += teamlib.load_dir(meta_dir, "meta")
            rows = []
            bad = 0
            for t in pool:
                ok, msg = teamlib.validate(t, fmt, ps_root)
                bad += (not ok)
                rows.append((t.name, t.team_id, "VALID" if ok else "INVALID",
                             ", ".join(t.species) if ok else msg[:120], ok))
            def paint():
                self.tree_teams.delete(*self.tree_teams.get_children())
                for name, tid, status, detail, ok in rows:
                    self.tree_teams.insert("", "end", values=(name, tid, status, detail),
                                           tags=("ok" if ok else "bad",))
                self.log(f"validated {len(rows)} teams, {bad} invalid")
                self._update_run_summary()
            self.ui(paint)
        self.bg(work, name="validate teams")

    # ---------------- Run tab ----------------
    def _build_run(self) -> None:
        p = self.p
        f = self.tab_run
        cfgrow = ttk.Frame(f)
        cfgrow.pack(fill="x")

        left = Card(cfgrow, p, "battle setup")
        left.pack(side="left", fill="both", expand=True)

        g = ttk.Frame(left, style="Panel.TFrame")
        g.pack(fill="x")
        def field(r, label, widget):
            ttk.Label(g, text=label, style="Panel.TLabel").grid(
                row=r, column=0, sticky="w", pady=4, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="w", pady=4)

        self.fmt_var = tk.StringVar(value=self.cfg["battle_format"])
        fmt_box = ttk.Combobox(g, textvariable=self.fmt_var, width=22,
                               values=teamlib.available_formats(self.cfg))
        fmt_box.bind("<<ComboboxSelected>>", lambda e: self._on_format_change())
        field(0, "Format", fmt_box)

        self.my_engine = tk.StringVar(value=self.cfg.get("engines.my_seat"))
        self.opp_engine = tk.StringVar(value=self.cfg.get("engines.opp_seat"))
        self.my_box = ttk.Combobox(g, textvariable=self.my_engine, width=22,
                                   state="readonly", values=list(ENGINE_INFO))
        self.opp_box = ttk.Combobox(g, textvariable=self.opp_engine, width=22,
                                    state="readonly", values=list(ENGINE_INFO))
        for b in (self.my_box, self.opp_box):
            b.bind("<<ComboboxSelected>>", lambda e: self._update_run_summary())
        field(1, "My seat", self.my_box)
        field(2, "Opponent seat", self.opp_box)

        self.n_battles = tk.IntVar(value=int(self.cfg.get("batch.battles_per_matchup")))
        sp = ttk.Spinbox(g, from_=1, to=100000, increment=50,
                         textvariable=self.n_battles, width=10,
                         command=self._update_run_summary)
        sp.bind("<KeyRelease>", lambda e: self._update_run_summary())
        field(3, "Battles per matchup", sp)

        self.workers = tk.IntVar(value=int(self.cfg.get("batch.workers")))
        field(4, "Workers", ttk.Spinbox(g, from_=1, to=64, textvariable=self.workers, width=10))

        self.run_name = ttk.Entry(g, width=24)
        self.run_name.insert(0, self.cfg["run_name"])
        field(5, "Run name", self.run_name)

        self.autostart = tk.BooleanVar(value=bool(self.cfg.get("server.auto_start")))
        field(6, "Auto-start server", ttk.Checkbutton(g, variable=self.autostart))

        right = Card(cfgrow, p, "estimate")
        right.pack(side="left", fill="both", padx=(12, 0))
        self.my_team_label = ttk.Label(right, text="(no team selected)",
                                       style="Panel.TLabel")
        self.my_team_label.pack(anchor="w")
        self.est_label = ttk.Label(right, text="", style="Panel.TLabel",
                                   justify="left", wraplength=330)
        self.est_label.pack(anchor="w", pady=8)
        self.warn_label = ttk.Label(right, text="", style="Panel.TLabel",
                                    foreground=p["warn"], wraplength=330, justify="left")
        self.warn_label.pack(anchor="w")

        ctrl = ttk.Frame(f)
        ctrl.pack(fill="x", pady=14)
        self.btn_run = ttk.Button(ctrl, text="▶  Start run  (Ctrl+R)",
                                  style="Accent.TButton", command=self.start_run)
        self.btn_run.pack(side="left")
        self.btn_stop = ttk.Button(ctrl, text="■  Stop  (Ctrl+S)", style="Danger.TButton",
                                   command=self.stop_run, state="disabled")
        self.btn_stop.pack(side="left", padx=8)
        ttk.Button(ctrl, text="Analyze + Report", command=self.do_report).pack(side="left", padx=8)

        prog = Card(f, p, "progress")
        prog.pack(fill="x")
        self.progress = ttk.Progressbar(prog, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(0, 8))
        stat = ttk.Frame(prog, style="Panel.TFrame")
        stat.pack(fill="x")
        self.lbl_count = ttk.Label(stat, text="0 / 0", style="Panel.TLabel",
                                   font=("Segoe UI", 12, "bold"))
        self.lbl_count.pack(side="left")
        self.lbl_rate = ttk.Label(stat, text="", style="Panel.TLabel",
                                  foreground=p["mut"])
        self.lbl_rate.pack(side="left", padx=16)
        self.lbl_eta = ttk.Label(stat, text="", style="Panel.TLabel", foreground=p["acc"])
        self.lbl_eta.pack(side="left")
        self.spark = Sparkline(stat, p, width=220, height=40)
        self.spark.pack(side="right")
        self.lbl_wr = ttk.Label(stat, text="win rate —", style="Panel.TLabel",
                                font=("Segoe UI", 12, "bold"))
        self.lbl_wr.pack(side="right", padx=14)

        self.tip = ttk.Label(f, text="", style="Muted.TLabel", wraplength=1000)
        self.tip.pack(fill="x", pady=(10, 0))
        self._cycle_tip()
        self._update_run_summary()

    def _cycle_tip(self) -> None:
        if self.cfg.get("ui.show_tips", True):
            self.tip.configure(text="tip · " + random.choice(TIPS))
        self.after(25000, self._cycle_tip)

    def _on_format_change(self) -> None:
        fmt = self.fmt_var.get()
        mine = self.root_dir / "teams" / "mine" / fmt
        metad = self.root_dir / "teams" / "meta" / fmt
        metad.mkdir(parents=True, exist_ok=True)
        self.cfg.set("battle_format", fmt)
        self.cfg.set("teams.meta_dir", str(metad.relative_to(self.root_dir)))
        picks = sorted(mine.glob("*.txt")) if mine.exists() else []
        if picks:
            self.cfg.set("teams.mine", str(picks[0].relative_to(self.root_dir)))
        self.cfg.save()
        self._update_run_summary()

    def _sync_engine_options(self) -> None:
        from ..engines import engine_available
        avail = []
        for name in ENGINE_INFO:
            ok, _ = engine_available(name, self.cfg)
            avail.append(name if ok else f"{name} (unavailable)")
        self.my_box.configure(values=avail)
        self.opp_box.configure(values=avail)

    def _update_run_summary(self) -> None:
        fmt = self.fmt_var.get()
        n = int(self.n_battles.get() or 0)
        metad = self.root_dir / "teams" / "meta" / fmt
        n_meta = len(list(metad.glob("*.txt"))) if metad.exists() else 0
        total = n * n_meta
        my_e = self.my_engine.get().split(" ")[0]
        opp_e = self.opp_engine.get().split(" ")[0]
        workers = max(int(self.workers.get() or 1), 1)
        from ..calibrate import estimate_seconds
        try:
            eta, src = estimate_seconds(db.connect(self.cfg.path_of("storage.db")),
                                        my_e, opp_e, total, workers, fmt)
        except Exception as exc:
            eta, src = None, f"estimate failed: {exc}"
        half = ci_halfwidth(n) * 100 if n else 0
        need = required_n(0.05)
        when = (f"≈ {human_time(eta)} across {workers} workers ({src})" if eta is not None
                else f"time: {src}")
        self.est_label.configure(text=(
            f"{n_meta} meta teams × {n} battles = {total:,} battles\n"
            f"{when}\n"
            f"±{half:.1f} pp CI per matchup at n={n}\n"
            f"(detecting a 5 pp change needs ~{need:,} per arm)"))
        warn = teamlib.mechanic_warning(fmt, self.cfg, [my_e, opp_e])
        msgs = []
        if warn:
            msgs.append(f"⚠ {warn}")
        if n_meta == 0:
            msgs.append("⚠ No meta teams for this format — generate or add some.")
        if n < 100:
            msgs.append("⚠ Small n: expect noise, not signal.")
        self.warn_label.configure(text="\n".join(msgs))
        mine_p = self.cfg.path_of("teams.mine")
        if mine_p.exists() and mine_p.is_file():
            try:
                t = teamlib.load_team(mine_p, "mine")
                self.my_team_label.configure(text=f"my team: {t.path.stem} ({t.team_id})")
            except Exception:
                pass

    def _persist_run_cfg(self) -> None:
        c = self.cfg
        c.set("battle_format", self.fmt_var.get())
        c.set("engines.my_seat", self.my_engine.get().split(" ")[0])
        c.set("engines.opp_seat", self.opp_engine.get().split(" ")[0])
        c.set("batch.battles_per_matchup", int(self.n_battles.get()))
        c.set("batch.workers", int(self.workers.get()))
        c.set("run_name", self.run_name.get().strip() or "run")
        c.set("server.auto_start", bool(self.autostart.get()))
        c.save()

    def start_server(self) -> None:
        def work():
            host = self.cfg.get("server.host")
            port = int(self.cfg.get("server.port"))
            if port_open(host, port):
                self.log(f"port {port} already serving")
            else:
                newp = free_port(host, port)
                if newp != port:
                    self.log(f"port {port} busy -> using {newp}")
                    self.cfg.set("server.port", newp)
                    self.cfg.save()
                    port = newp
            from ..server import server_from_cfg
            self.server = server_from_cfg(self.cfg, log=self.log)
            self.server.start()
            self.ui(self.refresh_doctor)
        self.bg(work, name="start server")

    def stop_server(self) -> None:
        if self.server:
            self.server.stop()
            self.log("server stopped")
        self.refresh_doctor()

    def smoke_test(self) -> None:
        def work():
            from ..scripted import smoke_test
            ok = asyncio.run(smoke_test(self.cfg, log=self.log))
            self.log("smoke test PASSED" if ok else "!! smoke test failed")
        self.bg(work, name="smoke test")

    def calibrate(self) -> None:
        def work():
            from ..calibrate import calibrate
            self._persist_run_cfg()
            calibrate(self.cfg, self.cfg.get("engines.my_seat"),
                      self.cfg.get("engines.opp_seat"), battles=10,
                      workers=int(self.cfg.get("batch.workers") or 1), log=self.log)
        self.bg(work, name="calibrate")

    def start_run(self) -> None:
        self._persist_run_cfg()
        mine = self.cfg.path_of("teams.mine")
        if not (mine.exists() and mine.is_file()):
            messagebox.showerror("No team", "Import and save your team on the Teams tab first.")
            self.nb.select(self.tab_teams)
            return

        def work():
            from ..runner import BatchRunner
            from ..telemetry import ingest_pending
            if self.cfg.get("server.auto_start") and not port_open(
                    self.cfg.get("server.host"), int(self.cfg.get("server.port"))):
                from ..server import server_from_cfg
                self.server = server_from_cfg(self.cfg, log=self.log)
                if not self.server.start():
                    self.log("!! could not start server; aborting")
                    return
            self.run_started = time.time()
            self.ui(lambda: (self.btn_run.configure(state="disabled"),
                             self.btn_stop.configure(state="normal"),
                             self.spark.values.clear()))
            self.runner = BatchRunner(
                self.cfg, log=self.log,
                on_progress=lambda d: self.q.put(("progress", d)))
            self.runner.run()
            con = db.connect(self.cfg.path_of("storage.db"))
            ingest_pending(self.cfg, con, log=self.log)
            try:
                md, html = report.build(self.cfg, run_id=self.runner.run_id, log=self.log)
                self.last_report = html
                self.ui(self.refresh_reports)
            except Exception as exc:
                self.log(f"report skipped: {exc}")
        self.bg(work, name="batch run")

    def stop_run(self) -> None:
        if self.runner:
            self.runner.stop()
            self.log("stop requested — finishing current shard…")
        self.btn_stop.configure(state="disabled")

    def _on_progress(self, d: dict) -> None:
        done, total = d["done"], d["total"]
        pct = 100 * done / total if total else 0
        self.progress.configure(value=pct)
        self.lbl_count.configure(text=f"{done:,} / {total:,}  ({pct:.0f}%)")
        rate = d.get("rate_per_s", 0)
        self.lbl_rate.configure(
            text=f"{rate*3600:,.0f} battles/hr" if rate else "")
        eta = d.get("eta_s", 0)
        if eta:
            finish = time.strftime("%H:%M", time.localtime(time.time() + eta))
            self.lbl_eta.configure(text=f"ETA {human_time(eta)} · done by {finish}")
        wr = d.get("wr", 0)
        n = d.get("n", 0)
        if n:
            lo, hi = wilson(int(wr * n), n)
            self.lbl_wr.configure(
                text=f"{wr*100:.1f}%  [{lo*100:.0f}–{hi*100:.0f}]",
                foreground=self.p["good"] if wr >= 0.5 else self.p["bad"])
            self.spark.push(wr)

    def do_report(self) -> None:
        def work():
            from ..telemetry import ingest_pending
            con = db.connect(self.cfg.path_of("storage.db"))
            ingest_pending(self.cfg, con, log=self.log)
            md, html = report.build(self.cfg, log=self.log)
            self.last_report = html
            self.ui(lambda: (self.refresh_reports(), self.nb.select(self.tab_res)))
        self.bg(work, name="report")

    # ---------------- Optimize tab ----------------
    def _build_optimize(self) -> None:
        p = self.p
        f = self.tab_opt
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        ttk.Label(bar, text="Optimizer", style="Head.TLabel").pack(side="left")
        ttk.Button(bar, text="Edit search space",
                   command=lambda: open_path(self.root_dir / "config" / "space.yaml")
                   ).pack(side="right")

        info = Card(f, p, "how this works")
        info.pack(fill="x", pady=10)
        ttk.Label(info, style="Panel.TLabel", justify="left", wraplength=1020,
                  foreground=p["mut"], text=(
                      "Coordinate descent over a curated candidate set, with successive-halving "
                      "races. The raw space (EVs × natures × items × moves × tera) is about 10^90 "
                      "for six Pokemon — unsearchable. You define a shortlist per Pokemon in "
                      "config/space.yaml; the optimizer walks one attribute at a time and only "
                      "accepts a change when its confidence interval clears the incumbent's.\n\n"
                      "Overfitting warning: you are optimizing against THIS bot on THIS gauntlet. "
                      "Keep hold-out teams, and re-confirm winners against a second engine."
                  )).pack(anchor="w")

        row = ttk.Frame(f)
        row.pack(fill="x", pady=6)
        ttk.Label(row, text="Sweeps").pack(side="left")
        self.sweeps = tk.IntVar(value=int(self.cfg.get("optimize.sweeps", 3)))
        ttk.Spinbox(row, from_=1, to=20, textvariable=self.sweeps, width=6).pack(
            side="left", padx=8)
        ttk.Label(row, text="Rungs (battles per stage)").pack(side="left", padx=(14, 0))
        self.rungs = ttk.Entry(row, width=18)
        self.rungs.insert(0, ",".join(str(x) for x in self.cfg.get("optimize.rungs")))
        self.rungs.pack(side="left", padx=8)
        self.btn_opt = ttk.Button(row, text="▶  Start optimizing", style="Accent.TButton",
                                  command=self.start_optimize)
        self.btn_opt.pack(side="left", padx=12)
        ttk.Button(row, text="Estimate cost", command=self.estimate_opt).pack(side="left")

        cols = ("sweep", "mon", "change", "new", "incumbent", "verdict")
        self.tree_opt = ttk.Treeview(f, columns=cols, show="headings", height=14)
        for c, w in zip(cols, (60, 140, 420, 130, 130, 100)):
            self.tree_opt.heading(c, text=c.title())
            self.tree_opt.column(c, width=w, anchor="w")
        self.tree_opt.pack(fill="both", expand=True, pady=10)
        self.tree_opt.tag_configure("acc", foreground=p["good"])
        self.tree_opt.tag_configure("rej", foreground=p["mut"])

    def estimate_opt(self) -> None:
        from ..optimize import load_space, space_size
        sp_path = self.root_dir / "config" / "space.yaml"
        if not sp_path.exists():
            messagebox.showinfo("No space file",
                                "config/space.yaml not found. Copy space.example.yaml "
                                "and edit it for your team.")
            return
        space = load_space(sp_path)
        joint, neigh = space_size(space)
        rungs = [int(x) for x in self.rungs.get().split(",") if x.strip()]
        per_cand = sum(rungs)
        total = neigh * per_cand * len(space) * int(self.sweeps.get())
        my_e = self.my_engine.get().split(" ")[0]
        opp_e = self.opp_engine.get().split(" ")[0]
        from ..calibrate import estimate_seconds
        eta, src = estimate_seconds(db.connect(self.cfg.path_of("storage.db")), my_e, opp_e,
                                    total, max(int(self.workers.get()), 1),
                                    self.cfg["battle_format"])
        self.log(f"search space: {joint:,} joint configs, {neigh} single-step neighbours")
        self.log(f"worst-case ≈ {total:,} battles ≈ "
                 + (human_time(eta) if eta is not None else "?") + f" [{src}] "
                 "(racing usually cuts this 5–20×)")

    def start_optimize(self) -> None:
        from ..optimize import (candidate_from_export, coordinate_descent,
                                load_space, to_export)
        sp_path = self.root_dir / "config" / "space.yaml"
        if not sp_path.exists():
            messagebox.showinfo("No space file",
                                "Create config/space.yaml first (copy space.example.yaml).")
            return
        self._persist_run_cfg()

        def work():
            import copy as _copy

            space = load_space(sp_path)
            mine = teamlib.load_team(self.cfg.path_of("teams.mine"), "mine")
            start = candidate_from_export(mine.export, space)
            rungs = tuple(int(x) for x in self.rungs.get().split(",") if x.strip())
            rng = random.Random(int(self.cfg.get("seed", 7)))
            base_dir = self.root_dir / "data" / "candidates"
            base_dir.mkdir(parents=True, exist_ok=True)

            fmt = self.cfg["battle_format"]
            metad = self.root_dir / "teams" / "meta" / fmt
            n_meta = max(len(list(metad.glob("*.txt"))), 1)

            # Make Stop work during optimization too.
            class _Flag:
                def __init__(self):
                    self.ev = threading.Event()
                def stop(self):
                    self.ev.set()
                @property
                def stop_flag(self):
                    return self.ev
            self.runner = _Flag()
            seen: dict[str, tuple[int, int]] = {}

            def evaluate(cand, n):
                """Play `n` more battles for this candidate; return the DELTA.

                Racing calls this repeatedly with increasing budgets, so it must
                report only the new battles, not the running total.
                """
                from ..runner import BatchRunner
                from ..telemetry import ingest_pending

                path = base_dir / f"cand_{cand.key}.txt"
                path.write_text(to_export(cand, space))

                sub = cfgmod.Config(_copy.deepcopy(self.cfg.raw))
                sub.set("teams.mine", str(path))
                sub.set("run_id_override", f"opt-{cand.key}")
                prev_w, prev_n = seen.get(cand.key, (0, 0))
                target = max(1, (prev_n + n) // n_meta)
                sub.set("batch.battles_per_matchup", target)

                r = BatchRunner(sub, log=lambda m: None)
                r.stop_flag = self.runner.stop_flag
                r.run()
                con = db.connect(sub.path_of("storage.db"))
                ingest_pending(sub, con, log=lambda m: None)
                s = db.run_summary(con, sub.run_id)
                tot_w, tot_n = int(s["wins"]), int(s["n"])
                seen[cand.key] = (tot_w, tot_n)
                return max(tot_w - prev_w, 0), max(tot_n - prev_n, 0)

            def on_step(rec):
                def paint():
                    self.tree_opt.insert("", "end", values=(
                        rec["sweep"] + 1, rec["mon"], rec["change"],
                        f"{rec['new_wr']*100:.1f}% n={rec['new_n']}",
                        f"{rec['inc_wr']*100:.1f}% n={rec['inc_n']}",
                        "ACCEPTED" if rec["accepted"] else "rejected"),
                        tags=("acc" if rec["accepted"] else "rej",))
                    self.tree_opt.see(self.tree_opt.get_children()[-1])
                self.ui(paint)

            best, hist = coordinate_descent(
                start, space, evaluate, rng, sweeps=int(self.sweeps.get()),
                rungs=rungs, log=self.log, on_step=on_step,
                should_stop=lambda: self.runner.stop_flag.is_set())
            out = self.root_dir / "teams" / "mine" / self.fmt_var.get() / "optimized.txt"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(to_export(best, space))
            self.log(f"optimized team written to {out}")
            self.log("Re-run it as a normal batch against the hold-out set before trusting it.")
            self.runner = None
        self.bg(work, name="optimize")

    # ---------------- Results tab ----------------
    def _build_results(self) -> None:
        p = self.p
        f = self.tab_res
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        ttk.Label(bar, text="Results", style="Head.TLabel").pack(side="left")
        ttk.Button(bar, text="Refresh", command=self.refresh_leaderboard).pack(side="right")
        ttk.Button(bar, text="Open reports folder",
                   command=lambda: open_path(self.cfg.path_of("storage.reports"))
                   ).pack(side="right", padx=6)

        lb = Card(f, p, "leaderboard — every team version tried")
        lb.pack(fill="both", expand=True, pady=10)
        cols = ("run", "team", "format", "seats", "n", "win %", "status")
        self.tree_lb = ttk.Treeview(lb, columns=cols, show="headings", height=11)
        for c, w in zip(cols, (230, 120, 110, 190, 80, 90, 90)):
            self.tree_lb.heading(c, text=c)
            self.tree_lb.column(c, width=w, anchor="w")
        self.tree_lb.pack(fill="both", expand=True)
        self.tree_lb.bind("<Double-1>", self.open_selected_report)

        rp = Card(f, p, "reports")
        rp.pack(fill="both", expand=True)
        self.list_reports = tk.Listbox(rp, height=7, bd=0, bg=p["panel2"], fg=p["fg"],
                                       selectbackground=p["acc"], highlightthickness=0,
                                       font=("Consolas", 9))
        self.list_reports.pack(fill="both", expand=True, pady=(0, 8))
        self.list_reports.bind("<Double-1>", lambda e: self.open_report_file())
        r = ttk.Frame(rp, style="Panel.TFrame")
        r.pack(fill="x")
        ttk.Button(r, text="Open in browser", style="Accent.TButton",
                   command=self.open_report_file).pack(side="left")
        ttk.Button(r, text="Open replays folder",
                   command=lambda: open_path(self.cfg.path_of("storage.replays"))
                   ).pack(side="left", padx=8)
        self.refresh_reports()
        self.refresh_leaderboard()

    def refresh_leaderboard(self) -> None:
        try:
            con = db.connect(self.cfg.path_of("storage.db"))
            rows = db.leaderboard(con)
        except Exception:
            return
        self.tree_lb.delete(*self.tree_lb.get_children())
        for r in rows:
            self.tree_lb.insert("", "end", iid=r["run_id"], values=(
                r["run_name"], (r["my_team_id"] or "")[:12], r["battle_format"],
                f"{r['my_engine']} vs {r['opp_engine']}", r["n"],
                f"{r['wr'] or 0:.1f}", r["status"]))

    def refresh_reports(self) -> None:
        d = self.cfg.path_of("storage.reports")
        self.list_reports.delete(0, "end")
        if not d.exists():
            return
        for p in sorted(d.glob("*.html"), key=lambda x: -x.stat().st_mtime):
            self.list_reports.insert("end", p.name)

    def open_report_file(self) -> None:
        sel = self.list_reports.curselection()
        if not sel:
            messagebox.showinfo("Pick one", "Select a report first.")
            return
        path = self.cfg.path_of("storage.reports") / self.list_reports.get(sel[0])
        webbrowser.open(path.as_uri())

    def open_selected_report(self, _evt=None) -> None:
        sel = self.tree_lb.selection()
        if not sel:
            return
        path = self.cfg.path_of("storage.reports") / f"{sel[0]}.html"
        if path.exists():
            webbrowser.open(path.as_uri())
        else:
            self.log(f"no report yet for {sel[0]} — run Analyze + Report")

    # ---------------- Settings tab ----------------
    def _build_settings(self) -> None:
        p = self.p
        f = self.tab_set
        ttk.Label(f, text="Settings", style="Head.TLabel").pack(anchor="w")

        c = Card(f, p, "engine interpreters (each needs its own venv)")
        c.pack(fill="x", pady=10)
        self.ent_fp = self._path_row(c, "foul-play python",
                                     self.cfg.get("engines.foulplay.python", ""))

        c2 = Card(f, p, "server")
        c2.pack(fill="x", pady=10)
        r = ttk.Frame(c2, style="Panel.TFrame")
        r.pack(fill="x")
        ttk.Label(r, text="Port", style="Panel.TLabel").pack(side="left")
        self.ent_port = ttk.Entry(r, width=10)
        self.ent_port.insert(0, str(self.cfg.get("server.port")))
        self.ent_port.pack(side="left", padx=8)
        ttk.Label(r, text="foul-play search ms", style="Panel.TLabel").pack(
            side="left", padx=(16, 0))
        self.ent_stms = ttk.Entry(r, width=10)
        self.ent_stms.insert(0, str(self.cfg.get("engines.foulplay.search_time_ms")))
        self.ent_stms.pack(side="left", padx=8)
        ttk.Label(r, text="parallelism", style="Panel.TLabel").pack(side="left", padx=(16, 0))
        self.ent_par = ttk.Entry(r, width=6)
        self.ent_par.insert(0, str(self.cfg.get("engines.foulplay.search_parallelism")))
        self.ent_par.pack(side="left", padx=8)

        c3 = Card(f, p, "interface")
        c3.pack(fill="x", pady=10)
        self.var_sound = tk.BooleanVar(value=bool(self.cfg.get("ui.sound_on_finish")))
        self.var_tips = tk.BooleanVar(value=bool(self.cfg.get("ui.show_tips")))
        ttk.Checkbutton(c3, text="Chime when a run finishes",
                        variable=self.var_sound).pack(anchor="w")
        ttk.Checkbutton(c3, text="Show rotating methodology tips",
                        variable=self.var_tips).pack(anchor="w")

        row = ttk.Frame(f)
        row.pack(fill="x", pady=12)
        ttk.Button(row, text="Save settings", style="Accent.TButton",
                   command=self.save_settings).pack(side="left")
        ttk.Button(row, text="Open config folder",
                   command=lambda: open_path(self.root_dir / "config")).pack(side="left", padx=8)
        ttk.Button(row, text="Reset database", style="Danger.TButton",
                   command=self.reset_db).pack(side="right")

        ttk.Label(f, style="Muted.TLabel", justify="left", wraplength=1000, text=(
            "Shortcuts: Ctrl+R run · Ctrl+S stop · F5 re-check environment · "
            "Ctrl+L clear log · Ctrl+Q quit")).pack(anchor="w", pady=10)

    def _path_row(self, parent, label, value):
        r = ttk.Frame(parent, style="Panel.TFrame")
        r.pack(fill="x", pady=4)
        ttk.Label(r, text=label, style="Panel.TLabel", width=20).pack(side="left")
        e = ttk.Entry(r, width=70)
        e.insert(0, value or "")
        e.pack(side="left", padx=8)
        ttk.Button(r, text="Browse", command=lambda: self._pick_into(e)).pack(side="left")
        return e

    def _pick_into(self, entry) -> None:
        path = filedialog.askopenfilename(title="Select python interpreter")
        if path:
            entry.delete(0, "end")
            entry.insert(0, path)

    def save_settings(self) -> None:
        c = self.cfg
        c.set("engines.foulplay.python", self.ent_fp.get().strip())
        try:
            c.set("server.port", int(self.ent_port.get()))
            c.set("engines.foulplay.search_time_ms", int(self.ent_stms.get()))
            c.set("engines.foulplay.search_parallelism", int(self.ent_par.get()))
        except ValueError:
            messagebox.showerror("Invalid", "Port and search settings must be numbers.")
            return
        c.set("ui.sound_on_finish", bool(self.var_sound.get()))
        c.set("ui.show_tips", bool(self.var_tips.get()))
        path = c.save()
        self.log(f"settings saved to {path}")
        self.refresh_doctor()

    def reset_db(self) -> None:
        if not messagebox.askyesno(
                "Reset database",
                "Delete ALL battle results, runs and leaderboard history?\n"
                "Team files and reports are kept. This cannot be undone."):
            return
        p = self.cfg.path_of("storage.db")
        try:
            for suffix in ("", "-wal", "-shm"):
                f = Path(str(p) + suffix)
                if f.exists():
                    f.unlink()
            self.log("database reset")
            self.refresh_leaderboard()
        except Exception as exc:
            messagebox.showerror("Failed", str(exc))

    # ---------------- misc ----------------
    def toggle_theme(self) -> None:
        new = "light" if self.cfg.get("ui.theme") == "dark" else "dark"
        self.cfg.set("ui.theme", new)
        self.cfg.save()
        messagebox.showinfo("Theme", f"Switched to {new}. Restart PokeLab to apply fully.")
        self.p = apply(self, new)

    def copy_diagnostics(self) -> None:
        txt = doctor.diagnostics_text(self.cfg)
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.log("diagnostics copied to clipboard")
        messagebox.showinfo("Diagnostics", txt)

    def _offer_resume(self) -> None:
        try:
            con = db.connect(self.cfg.path_of("storage.db"))
            unfinished = db.unfinished_runs(con)
        except Exception:
            return
        if not unfinished:
            return
        r = unfinished[0]
        if messagebox.askyesno(
                "Unfinished run found",
                f"Run '{r['run_name']}' stopped at {r['done']}/{r['total']} battles.\n\n"
                "Resume it? (Starting a run with the same settings continues where "
                "it left off — nothing is duplicated.)"):
            self.nb.select(self.tab_run)
            self.log(f"resume: {r['run_id']} at {r['done']}/{r['total']}")

    def on_close(self) -> None:
        if self.busy and not messagebox.askyesno(
                "Quit", "A task is still running. Stop it and quit?"):
            return
        try:
            if self.runner:
                self.runner.stop()
            if self.server:
                self.server.stop()
            self._persist_run_cfg()
        except Exception:
            pass
        self.destroy()


def launch(root_dir: Path) -> None:
    app = App(root_dir)
    app.mainloop()
