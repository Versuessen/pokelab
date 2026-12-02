"""Colour palettes, ttk styling, and small custom widgets."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

DARK = {
    "bg": "#0f1115", "panel": "#171a21", "panel2": "#1d212b", "fg": "#e6e6e6",
    "mut": "#9aa0aa", "acc": "#7aa2f7", "good": "#9ece6a", "bad": "#f7768e",
    "warn": "#e0af68", "line": "#262b36", "sel": "#2a3350",
}
LIGHT = {
    "bg": "#f5f6f8", "panel": "#ffffff", "panel2": "#eceef2", "fg": "#1a1d23",
    "mut": "#5f6672", "acc": "#2f5fd0", "good": "#2e7d32", "bad": "#c62828",
    "warn": "#a06000", "line": "#d3d7de", "sel": "#cfe0ff",
}

MONO = ("Consolas" if tk.TkVersion else "Courier", 10)


def palette(name: str) -> dict:
    return DARK if name == "dark" else LIGHT


def apply(root: tk.Misc, name: str) -> dict:
    p = palette(name)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    root.configure(bg=p["bg"])
    style.configure(".", background=p["bg"], foreground=p["fg"],
                    fieldbackground=p["panel"], bordercolor=p["line"],
                    lightcolor=p["line"], darkcolor=p["line"])
    style.configure("TFrame", background=p["bg"])
    style.configure("Panel.TFrame", background=p["panel"], relief="flat")
    style.configure("TLabel", background=p["bg"], foreground=p["fg"])
    style.configure("Panel.TLabel", background=p["panel"], foreground=p["fg"])
    style.configure("Muted.TLabel", background=p["bg"], foreground=p["mut"])
    style.configure("Head.TLabel", background=p["bg"], foreground=p["acc"],
                    font=("Segoe UI", 13, "bold"))
    style.configure("Big.TLabel", background=p["bg"], foreground=p["fg"],
                    font=("Segoe UI", 22, "bold"))
    style.configure("Good.TLabel", background=p["bg"], foreground=p["good"])
    style.configure("Bad.TLabel", background=p["bg"], foreground=p["bad"])
    style.configure("Warn.TLabel", background=p["bg"], foreground=p["warn"])

    style.configure("TButton", background=p["panel2"], foreground=p["fg"],
                    borderwidth=0, focusthickness=0, padding=(12, 7))
    style.map("TButton",
              background=[("active", p["sel"]), ("disabled", p["panel"])],
              foreground=[("disabled", p["mut"])])
    style.configure("Accent.TButton", background=p["acc"], foreground="#0b0d12",
                    font=("Segoe UI", 10, "bold"), padding=(16, 9))
    style.map("Accent.TButton", background=[("active", p["good"])])
    style.configure("Danger.TButton", background=p["bad"], foreground="#ffffff")

    style.configure("TNotebook", background=p["bg"], borderwidth=0, tabmargins=(6, 6, 6, 0))
    style.configure("TNotebook.Tab", background=p["panel"], foreground=p["mut"],
                    padding=(18, 9), borderwidth=0)
    style.map("TNotebook.Tab",
              background=[("selected", p["bg"])],
              foreground=[("selected", p["acc"])])

    style.configure("TEntry", fieldbackground=p["panel"], foreground=p["fg"],
                    insertcolor=p["fg"], borderwidth=1, padding=5)
    style.configure("TCombobox", fieldbackground=p["panel"], background=p["panel"],
                    foreground=p["fg"], arrowcolor=p["fg"], padding=4)
    root.option_add("*TCombobox*Listbox.background", p["panel"])
    root.option_add("*TCombobox*Listbox.foreground", p["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["acc"])

    style.configure("TCheckbutton", background=p["bg"], foreground=p["fg"])
    style.map("TCheckbutton", background=[("active", p["bg"])])
    style.configure("Horizontal.TProgressbar", background=p["acc"],
                    troughcolor=p["panel"], borderwidth=0, thickness=18)
    style.configure("Treeview", background=p["panel"], fieldbackground=p["panel"],
                    foreground=p["fg"], borderwidth=0, rowheight=24)
    style.configure("Treeview.Heading", background=p["panel2"], foreground=p["mut"],
                    borderwidth=0, padding=6)
    style.map("Treeview", background=[("selected", p["sel"])])
    style.configure("TSeparator", background=p["line"])
    style.configure("Vertical.TScrollbar", background=p["panel2"],
                    troughcolor=p["bg"], borderwidth=0, arrowcolor=p["mut"])
    return p


class Console(tk.Text):
    """Read-only log pane with severity colouring and autoscroll toggle."""

    def __init__(self, master, p: dict, height: int = 14, **kw):
        super().__init__(master, height=height, wrap="word", bd=0,
                         bg=p["panel"], fg=p["fg"], insertbackground=p["fg"],
                         font=("Consolas", 9), padx=10, pady=8,
                         highlightthickness=0, **kw)
        self.p = p
        self.autoscroll = True
        self.tag_configure("err", foreground=p["bad"])
        self.tag_configure("warn", foreground=p["warn"])
        self.tag_configure("ok", foreground=p["good"])
        self.tag_configure("mut", foreground=p["mut"])
        self.configure(state="disabled")

    def write(self, msg: str) -> None:
        low = str(msg).lower()
        tag = ""
        if "!!" in low or "fail" in low or "error" in low or "traceback" in low:
            tag = "err"
        elif "warn" in low or "[warn]" in low:
            tag = "warn"
        elif "ok" in low or "done" in low or " up " in low or "finished" in low:
            tag = "ok"
        elif low.startswith("[ps]"):
            tag = "mut"
        self.configure(state="normal")
        self.insert("end", str(msg).rstrip() + "\n", tag)
        # Cap buffer so multi-hour runs don't grow memory without bound.
        if int(self.index("end-1c").split(".")[0]) > 3000:
            self.delete("1.0", "800.0")
        self.configure(state="disabled")
        if self.autoscroll:
            self.see("end")

    def clear(self) -> None:
        self.configure(state="normal")
        self.delete("1.0", "end")
        self.configure(state="disabled")


class Card(ttk.Frame):
    """A titled panel."""

    def __init__(self, master, p: dict, title: str = "", **kw):
        super().__init__(master, style="Panel.TFrame", padding=12, **kw)
        self.p = p
        if title:
            ttk.Label(self, text=title.upper(), style="Panel.TLabel",
                      font=("Segoe UI", 8, "bold"),
                      foreground=p["mut"]).pack(anchor="w", pady=(0, 8))


class Sparkline(tk.Canvas):
    """Tiny inline trend chart for rolling win rate."""

    def __init__(self, master, p: dict, width=240, height=42):
        super().__init__(master, width=width, height=height, bg=p["panel"],
                         highlightthickness=0, bd=0)
        self.p, self.w, self.h = p, width, height
        self.values: list[float] = []

    def push(self, v: float) -> None:
        self.values.append(v)
        if len(self.values) > 120:
            self.values.pop(0)
        self.redraw()

    def redraw(self) -> None:
        self.delete("all")
        p, vals = self.p, self.values
        mid = self.h / 2
        self.create_line(0, mid, self.w, mid, fill=p["line"], dash=(2, 3))
        if len(vals) < 2:
            self.create_text(self.w / 2, mid, text="collecting data…",
                             fill=p["mut"], font=("Segoe UI", 8))
            return
        lo, hi = min(min(vals), 0.35), max(max(vals), 0.65)
        rng = max(hi - lo, 1e-6)
        step = self.w / (len(vals) - 1)
        pts = []
        for i, v in enumerate(vals):
            x = i * step
            y = self.h - 4 - ((v - lo) / rng) * (self.h - 8)
            pts += [x, y]
        colour = p["good"] if vals[-1] >= 0.5 else p["bad"]
        self.create_line(*pts, fill=colour, width=2, smooth=True)
        self.create_text(self.w - 4, 9, anchor="e", text=f"{vals[-1]*100:.1f}%",
                         fill=colour, font=("Segoe UI", 9, "bold"))
