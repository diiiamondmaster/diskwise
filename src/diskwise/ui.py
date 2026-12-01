"""DiskWise main window: responsive drive-card grid, detail view, settings.

Layout strategy for "sleek in any aspect ratio / size / drive count":
  * The card grid is a flow layout computed in Python: card width adapts to
    the window width (target 300-460px, reflows as the window resizes).
  * Fonts and paddings come from Theme (ui_scale + density), so everything
    scales together.
  * Drive cards keep a fixed min height; the grid scrolls vertically when
    there are more drives than fit.
  * Detail view and settings slide over the same scroll canvas, keeping the
    header constant.
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from functools import partial

from . import VERSION
from . import config as cfgmod
from .drive import DriveSnapshot, fmt_size
from .smart import DriveMonitor, is_elevated, elevation_hint, SmartctlError, smartctl_path
from .theme import Theme, THEMES, THEME_ORDER, hex_rgb, pick_font_family
from .updater import Updater, UpdateState
from .widgets import RingGauge, Sparkline, Tooltip, Toast, AutoScrollbar

CARD_MIN_W, CARD_TARGET_W, CARD_MAX_W = 285, 335, 470
CARD_MIN_H = 210


# ============================================================ drive card
class DriveCard(tk.Frame):
    """One drive's card: gauge + name/model + temp + sparkline + status chips."""

    def __init__(self, master, app: "App", snap: DriveSnapshot):
        self.app = app
        self.theme = app.theme
        self.snap = snap
        super().__init__(
            master, bg=self.theme["surface"],
            highlightbackground=self.theme["border"], highlightthickness=1)
        self._build()
        self._fill(snap)
        self.bind("<Button-1>", lambda e=None: self.app.open_detail(self.snap.key))
        self._cursor_hand()

    def _cursor_hand(self):
        self.configure(cursor="hand2")
        for w in self.winfo_children():
            try:
                w.configure(cursor="hand2")
            except tk.TclError:
                pass

    def _build(self):
        t = self.theme
        pad = t.pad_px(12)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        # ---- header: name + type + model + hide button
        head = tk.Frame(self, bg=t["surface"])
        head.grid(row=0, column=0, sticky="ew", padx=pad, pady=(pad, 4))
        head.columnconfigure(1, weight=1)
        tk.Label(head, text=self.snap.name.upper(), bg=t["surface"],
                 fg=t["accent"], font=t.f_h2).grid(row=0, column=0, sticky="w")
        kind = self.snap.rotation or ("NVMe" if self.snap.is_nvme() else "HDD")
        tk.Label(head, text=kind, bg=t["surface"], fg=t["text_dim"],
                 font=t.f_small).grid(row=0, column=2, sticky="e")
        hide = tk.Label(head, text="⨯", bg=t["surface"], fg=t["text_dim"],
                        font=t.f_small, cursor="hand2", padx=4)
        hide.grid(row=0, column=3, sticky="e")

        def _hide_click(e=None):
            # ignore synthetic/no-position events: during rapid reflows a
            # stale <Button-1> can land on the ⨯ the instant a card is
            # re-created, re-hiding a drive the user just unhid
            if e is not None and getattr(e, "x", -1) == -1 \
                    and getattr(e, "y", -1) == -1:
                return
            self.app.hide_drive(self.snap)

        hide.bind("<Button-1>", _hide_click)
        hide.bind("<Enter>", lambda e=None: hide.configure(fg=t["warn"]))
        hide.bind("<Leave>", lambda e=None: hide.configure(fg=t["text_dim"]))
        Tooltip(hide, "Hide this drive from the dashboard (undo in "
                      "Settings → Hidden drives)", t)
        self._model_txt = self.snap.model or self.snap.device
        self.model_lbl = tk.Label(head, text=self._elide(self._model_txt, 34),
                                  bg=t["surface"], fg=t["text"],
                                  font=t.f_body, anchor="w")
        self.model_lbl.grid(row=1, column=0, columnspan=4, sticky="ew")
        Tooltip(self.model_lbl, lambda: self._model_txt, t)

        # ---- middle: gauge | temp + status pill + problem headline
        body = tk.Frame(self, bg=t["surface"])
        body.grid(row=1, column=0, sticky="nsew", padx=pad, pady=2)
        body.columnconfigure(1, weight=1)
        gsz = int(82 * t.scale)
        self.gauge = RingGauge(body, t, score=self.snap.health_score,
                               color=t.score_color(self.snap.health_score),
                               thickness=max(5, int(7 * t.scale)),
                               width=gsz, height=gsz)
        self.gauge.grid(row=0, column=0, sticky="ns", padx=(0, 12))
        info = tk.Frame(body, bg=t["surface"])
        info.grid(row=0, column=1, sticky="nsew")
        info.columnconfigure(0, weight=1)
        self.temp_lbl = tk.Label(info, bg=t["surface"], font=t.f_display)
        self.temp_lbl.grid(row=0, column=0, sticky="w")
        self.temp_sub = tk.Label(info, text="", bg=t["surface"],
                                 fg=t["text_dim"], font=t.f_small, anchor="w")
        self.temp_sub.grid(row=1, column=0, sticky="w")
        # status pill
        self.status_lbl = tk.Label(info, bg=t["surface"], font=t.f_small_b,
                                   anchor="w", padx=8, pady=2)
        self.status_lbl.grid(row=2, column=0, sticky="w", pady=(5, 0))
        # plain-English problem headline (unhealthy drives)
        self.problem_lbl = tk.Label(info, text="", bg=t["surface"],
                                    font=t.f_small, anchor="w", wraplength=190,
                                    justify="left")
        self.problem_lbl.grid(row=3, column=0, sticky="w", pady=(3, 0))

        # ---- sparkline: full card width, own row
        self.spark = Sparkline(self, t, self.snap.temp_history,
                               color=t.temp_color(self.snap.temperature),
                               height=int(40 * t.scale))
        self.spark.grid(row=2, column=0, sticky="ew", padx=pad)

        # ---- chips row
        chips = tk.Frame(self, bg=t["surface"])
        chips.grid(row=3, column=0, sticky="ew", padx=pad, pady=(4, pad))
        self.chips_frame = chips
        self._chips: list[tk.Label] = []

    def _elide(self, s: str, n: int) -> str:
        s = s.strip()
        return s if len(s) <= n else s[: n - 1] + "…"

    def _fill(self, s: DriveSnapshot):
        t = self.theme
        c_health = t.score_color(s.health_score)
        self.gauge.set_score(s.health_score, c_health)

        # attention border: red for failing, amber for warning - the card
        # itself flags unhealthy drives before any number is read
        border = t["bad"] if s.overall_health == "failing" else (
            t["warn"] if s.overall_health == "warning" else t["border"])
        self.configure(highlightbackground=border,
                       highlightthickness=2 if s.overall_health in
                       ("failing", "warning") else 1)

        temp_txt, temp_c = self.app.format_temp(s.temperature)
        self.temp_lbl.configure(text=temp_txt, fg=t.temp_color(s.temperature))
        sub = []
        if s.capacity:
            sub.append(s.capacity_str)
        if s.power_on_hours is not None:
            sub.append(self._hours_str(s.power_on_hours))
        self.temp_sub.configure(text="  ·  ".join(sub) if sub else s.device)

        c_health = t.health_color(s.overall_health)
        self.status_lbl.configure(
            text=("  " + s.status_word() + "  "), bg=c_health,
            fg="#10141c" if c_health != t["text_dim"] else t["text"])

        # plain-English problem headline (first problem only; full list in
        # the detail view)
        probs = s.problems(self.app.cfg.get("warn_temp_c", 45),
                           self.app.cfg.get("crit_temp_c", 55))
        if probs and not s.error:
            self.problem_lbl.configure(
                text="⚠ " + probs[0][0], fg=t.health_color(s.overall_health))
            Tooltip(self.problem_lbl,
                    lambda: "\n\n".join(f"{h}\n{d}" for h, d in probs), t)
        else:
            self.problem_lbl.configure(text="")

        self.spark.set_data(s.temp_history, t.temp_color(s.temperature))

        # chips: worst attributes
        for c in self._chips:
            c.destroy()
        self._chips = []
        if s.error:
            self._add_chip("⚠ " + s.error, t["warn"], "#10141c")
            return
        for a in s.worst_attrs(3):
            label = s.friendly_attr_name(a)
            val = a.raw_str if a.raw_num not in (None,) and a.raw_num != 0 else f"OK {a.value}"
            if a.aid == 9:
                val = self._hours_str(a.raw_num or 0)
            if a.aid == 12:
                val = f"{a.raw_num} cycles"
            chip = f"{label}: {val}"
            near = a.thresh and a.value < a.thresh + 15 and a.value < 95
            if a.failing:
                self._add_chip(chip, t["bad"], "#10141c")
            elif near:
                self._add_chip(chip, t["warn"], "#10141c")
            else:
                self._add_chip(chip, t["surface2"], t["text_dim"])
        if not s.attrs and not s.is_nvme():
            self._add_chip("no SMART attributes", t["surface2"], t["text_dim"])

    def _add_chip(self, text: str, bg: str, fg: str | None = None):
        t = self.theme
        c = tk.Label(self.chips_frame, text=text, bg=bg,
                     fg=fg or t["text"], font=t.f_tiny,
                     padx=7, pady=3)
        c.pack(side="left", padx=(0, 5))
        self._chips.append(c)

    @staticmethod
    def _hours_str(h: int) -> str:
        if h >= 8760:
            return f"{h / 8760:.1f} yr on"
        return f"{h:,} h on"

    def refresh(self, snap: DriveSnapshot):
        self.snap = snap
        try:
            self._fill(snap)
        except tk.TclError:
            # the card was destroyed mid-update by a concurrent reflow
            # (e.g. a USB drive vanished and the grid re-laid out) -
            # nothing left to update, let the reflow own the widget
            pass


# ============================================================ card grid page
class CardGridPage(tk.Frame):
    """Vertical scroll area holding the responsive card flow."""

    def __init__(self, master, app: "App"):
        super().__init__(master, bg=app.theme["bg"])
        self.app = app
        self.theme = app.theme
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, bg=self.theme["bg"], highlightthickness=0)
        self.scroll = AutoScrollbar(
            self, orient="vertical", command=self.canvas.yview,
            bg=self.theme["surface2"], troughcolor=self.theme["bg"],
            activebackground=self.theme["border"],
            highlightbackground=self.theme["bg"], bd=0, relief="flat",
            width=int(11 * self.theme.scale), elementborderwidth=1)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scroll.grid(row=0, column=1, sticky="ns")
        self.inner = tk.Frame(self.canvas, bg=self.theme["bg"])
        self._win = self.canvas.create_window((0, 0), window=self.inner,
                                              anchor="nw")
        self.inner.bind(
            "<Configure>",
            lambda e=None: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind(
            "<Configure>",
            lambda e=None: self.canvas.itemconfigure(self._win, width=e.width))
        # wheel scrolling: bind to this canvas + all children at runtime
        self._bind_wheel(self.canvas)
        self.inner.bind("<Configure>", self._relayout, add="+")
        self.bind("<Configure>", self._relayout, add="+")
        self.cards: dict[str, DriveCard] = {}
        self._empty_built = False
        self._card_width = CARD_TARGET_W * self.theme.scale

    # ---------------- wheel
    def _bind_wheel(self, w):
        w.bind("<MouseWheel>", self._on_wheel)
        w.bind("<Button-4>", self._on_wheel)
        w.bind("<Button-5>", self._on_wheel)

    def _on_wheel(self, e):
        if not self.canvas.yview() == (0.0, 1.0):
            step = -1 if e.delta > 0 or e.num == 4 else 1
            self.canvas.yview_scroll(int(step), "units")
        return "break"

    # ---------------- layout
    def _relayout(self, _e=None):
        W = self.canvas.winfo_width()
        if W <= 1:
            self.after(80, self._relayout)
            return
        # debounce: resize storms would otherwise rebuild the grid per event
        if getattr(self, "_relayout_job", None):
            self.after_cancel(self._relayout_job)
        self._relayout_job = self.after(90, lambda: self._reflow(W))

    def _reflow(self, canvas_w: int, force: bool = False):
        t = self.theme
        target = CARD_TARGET_W * t.scale
        minw = CARD_MIN_W * t.scale
        maxw = CARD_MAX_W * t.scale
        avail = canvas_w - 2 * t.pad_px(16)
        cols = max(1, int(avail // target) or 1)
        cw = int(avail / cols)
        if cw < minw and cols > 1:
            cols -= 1
            cw = int(avail / cols)
        cw = max(int(minw), min(int(maxw), cw))
        # skip identical relayouts (same cols + card width + drive set);
        # never skip when we went from cards -> no cards: the empty state
        # still needs to be built (and stale widgets torn down)
        if (not force and getattr(self, "_cols", None) == cols
                and getattr(self, "_cw", None) == cw
                and set(self.cards.keys()) == set(self.app.snap_by_key.keys())
                and (self.cards or not getattr(self, "_empty_built", False))):
            return
        self._cols = cols
        self._cw = cw
        # clear any previous empty state before rebuilding
        self._empty_built = False
        for w in list(self.inner.winfo_children()):
            if not isinstance(w, DriveCard):
                w.destroy()
        for c in list(self.cards.values()):
            c.destroy()
        self.cards.clear()
        snaps = self.app.snapshots
        order = self._sorted(snaps)
        rows = math.ceil(max(1, len(order)) / cols) if order else 1
        for r in range(rows):
            self.inner.rowconfigure(r, weight=0)
        # configure the columns we need, and CLEAR any stale columns left
        # over from a wider layout (uniform groups would otherwise keep
        # squeezing the new layout)
        old_ncols = getattr(self, "_ncols", 0)
        for c in range(max(cols, old_ncols)):
            if c < cols:
                self.inner.columnconfigure(c, weight=1, uniform="cards")
            else:
                self.inner.columnconfigure(c, weight=0, uniform="")
        self._ncols = cols
        for i, s in enumerate(order):
            card = DriveCard(self.inner, self.app, s)
            card.grid(row=i // cols, column=i % cols,
                      sticky="nsew", padx=t.pad_px(8), pady=t.pad_px(8))
            self.cards[s.key] = card
        # empty state
        if not order:
            self._empty_state()
            self._empty_built = True

    def _sorted(self, snaps: list[DriveSnapshot]) -> list[DriveSnapshot]:
        mode = self.app.cfg.get("sort_drives", "model")
        wt = self.app.cfg.get("warn_temp_c", 45)
        ct = self.app.cfg.get("crit_temp_c", 55)

        def sev(s: DriveSnapshot):
            """0 healthy .. 3 failing - worse sorts first in 'problems' mode."""
            if s.overall_health == "failing":
                return 3
            if s.overall_health == "warning":
                return 2
            if s.overall_health == "unknown":
                return 1
            return 0

        keyfns = {
            "model": lambda s: (s.model or s.name).lower(),
            "name": lambda s: s.name.lower(),
            "temp": lambda s: (-(s.temperature or -1), s.name),
            "health": lambda s: (s.health_score, s.name),
            "capacity": lambda s: (-s.capacity, s.name),
            # problems-first: failing before warning before healthy, then by
            # how many distinct problems each drive has
            "problems": lambda s: (-sev(s), -len(s.problems(wt, ct)), s.name),
        }
        k = keyfns.get(mode, keyfns["model"])
        return sorted([s for s in snaps], key=k)

    def _empty_state(self):
        t = self.theme
        f = tk.Frame(self.inner, bg=t["bg"])
        f.grid(row=0, column=0, sticky="ew", pady=60)
        msg = "No drives detected"
        sub = self.app.monitor.last_error or ""
        n_hidden = len(self.app.hidden_ids()) if hasattr(self.app, "hidden_ids") else 0
        if n_hidden and not sub:
            sub = (f"{n_hidden} drive{'s' if n_hidden != 1 else ''} hidden — "
                   "unhide them in Settings.")
        icon = "○  "
        tk.Label(f, text=icon + msg, bg=t["bg"], fg=t["text"],
                 font=t.f_h1).pack(pady=(0, 6))
        tk.Label(f, text=sub or "Check that smartmontools is installed.",
                 bg=t["bg"], fg=t["text_dim"], font=t.f_body,
                 wraplength=420, justify="center").pack()
        btns = tk.Frame(f, bg=t["bg"])
        btns.pack(pady=12)
        b = tk.Button(btns, text="Retry scan", command=self.app.refresh_now,
                      bg=t["surface2"], fg=t["text"], relief="flat",
                      activebackground=t["surface"], activeforeground=t["accent"],
                      font=t.f_body_b, padx=14, pady=6, cursor="hand2",
                      bd=0)
        b.pack(side="left", padx=4)
        if sub and "hidden" in sub:
            u = tk.Button(btns, text="Settings…", command=self.app.open_settings,
                          bg=t["surface2"], fg=t["text"], relief="flat",
                          activebackground=t["surface"],
                          activeforeground=t["accent"],
                          font=t.f_body_b, padx=14, pady=6, cursor="hand2",
                          bd=0)
            u.pack(side="left", padx=4)

    # ---------------- data
    def refresh(self):
        # called after every poll: update cards in place, destroy stale
        # ones, and reflow when the drive SET changed (including to/from
        # empty - the empty state must appear when the last card goes)
        for key, card in list(self.cards.items()):
            snap = self.app.snap_by_key.get(key)
            if snap is None:
                card.destroy()
                del self.cards[key]
            else:
                card.refresh(snap)
        if set(self.cards.keys()) != set(self.app.snap_by_key.keys()):
            self._reflow(self.canvas.winfo_width() or 800)
        elif not self.cards and not self._empty_built:
            # every card vanished between two identical-set reflows
            self._reflow(self.canvas.winfo_width() or 800, force=True)

    def rebuild(self):
        self._reflow(self.canvas.winfo_width() or 800, force=True)


# ============================================================ detail page
class DetailPage(tk.Frame):
    """Deep-dive view for one drive: full attribute table + history."""

    def __init__(self, master, app: "App"):
        super().__init__(master, bg=app.theme["bg"])
        self.app = app
        self.theme = app.theme
        self.key: str | None = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        # header
        head = tk.Frame(self, bg=self.theme["bg"])
        head.grid(row=0, column=0, sticky="ew", padx=self.theme.pad_px(18),
                  pady=(self.theme.pad_px(10), 4))
        head.columnconfigure(1, weight=1)
        back = tk.Label(head, text="  ‹  All drives", bg=self.theme["bg"],
                        fg=self.theme["accent"], font=self.theme.f_body_b,
                        cursor="hand2")
        back.grid(row=0, column=0, sticky="w")
        back.bind("<Button-1>", lambda e=None: self.app.show_grid())
        self.title = tk.Label(head, text="", bg=self.theme["bg"],
                              fg=self.theme["text"], font=self.theme.f_h1)
        self.title.grid(row=0, column=1, sticky="w", padx=12)
        self.health_badge = tk.Label(head, text="", font=self.theme.f_small_b,
                                     padx=10, pady=3)
        self.health_badge.grid(row=0, column=2, sticky="e")
        # body scroll
        self.canvas = tk.Canvas(self, bg=self.theme["bg"], highlightthickness=0)
        self.scroll = AutoScrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.scroll.grid(row=1, column=1, sticky="ns")
        self.inner = tk.Frame(self.canvas, bg=self.theme["bg"])
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e=None: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e=None: self.canvas.itemconfigure(
            self._win, width=e.width))
        self._bind_wheel(self.canvas)
        self._body: tk.Frame | None = None

    def _bind_wheel(self, w):
        w.bind("<MouseWheel>", self._on_wheel)
        w.bind("<Button-4>", self._on_wheel)
        w.bind("<Button-5>", self._on_wheel)

    def _on_wheel(self, e):
        if self.canvas.yview() != (0.0, 1.0):
            step = -1 if e.delta > 0 or e.num == 4 else 1
            self.canvas.yview_scroll(int(step), "units")
        return "break"

    def show(self, key: str):
        self.key = key
        self._render()
        self.lift()
        self.pack(fill="both", expand=True)
        self.app.grid_page.pack_forget()

    def close(self):
        self.pack_forget()
        self.app.grid_page.pack(fill="both", expand=True)

    def refresh(self):
        if self.key and self.winfo_ismapped():
            self._render()

    def _render(self):
        s = self.app.snap_by_key.get(self.key)
        if s is None:
            self.close()
            return
        t = self.theme
        if self._body:
            self._body.destroy()
        pad = t.pad_px(16)
        body = tk.Frame(self.inner, bg=t["bg"])
        body.pack(fill="both", expand=True, padx=t.pad_px(6), pady=(4, 24))
        self._body = body
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(2, weight=1)

        # ---- hero row: gauge + facts + big sparkline
        hero = tk.Frame(body, bg=t["surface"], highlightbackground=t["border"],
                        highlightthickness=1)
        hero.grid(row=0, column=0, columnspan=3, sticky="ew", padx=pad, pady=pad)
        hero.columnconfigure(1, weight=1)
        hero.rowconfigure(0, weight=1)
        gauge = RingGauge(hero, t, s.health_score,
                          color=t.score_color(s.health_score), thickness=10)
        gauge.configure(width=int(120 * t.scale), height=int(120 * t.scale))
        gauge.grid(row=0, column=0, sticky="ns", padx=pad, pady=pad)
        facts = tk.Frame(hero, bg=t["surface"])
        facts.grid(row=0, column=1, sticky="nsew", padx=pad, pady=pad)
        facts.columnconfigure(1, weight=1)
        rows = [
            ("Model", s.model or "—"),
            ("Serial", s.serial or "—"),
            ("Firmware", s.firmware or "—"),
            ("Capacity", s.capacity_str or "—"),
            ("Type", s.rotation or ("NVMe" if s.is_nvme() else "—")),
            ("Interface", s.interface.upper() or "—"),
            ("Power-on", self._hours(s.power_on_hours)),
            ("Power cycles", f"{s.power_cycles:,}" if s.power_cycles is not None else "—"),
            ("SMART status", s.smart_status),
            ("Device", s.device),
        ]
        if s.is_nvme() and s.nvme_health:
            rows += [
                ("NAND used", f"{s.nvme_health.get('percentage_used', '?')}%"),
                ("Host writes", fmt_size((s.nvme_health.get('host_writes_gib') or 0) * (1 << 30)) or "—"),
                ("Host reads", fmt_size((s.nvme_health.get('host_reads_gib') or 0) * (1 << 30)) or "—"),
                ("Unsafe shutdowns", str(s.nvme_health.get("unsafe_shutdowns", "—"))),
                ("Media errors", str(s.nvme_health.get("media_errors", "—"))),
            ]
        for i, (k, v) in enumerate(rows):
            tk.Label(facts, text=k, bg=t["surface"], fg=t["text_dim"],
                     font=t.f_small, anchor="w").grid(row=i, column=0, sticky="w",
                                                      pady=1)
            tk.Label(facts, text=v, bg=t["surface"], fg=t["text"],
                     font=t.f_mono_s, anchor="w").grid(row=i, column=1,
                                                       sticky="w", padx=(12, 0))
        # temp + sparkline column
        right = tk.Frame(hero, bg=t["surface"])
        right.grid(row=0, column=2, sticky="ns", padx=pad, pady=pad)
        temp_txt, _ = self.app.format_temp(s.temperature)
        tk.Label(right, text=temp_txt, bg=t["surface"],
                 fg=t.temp_color(s.temperature), font=t.f_display).pack()
        tk.Label(right, text="current temperature", bg=t["surface"],
                 fg=t["text_dim"], font=t.f_tiny).pack()
        spark = Sparkline(right, t, s.temp_history,
                          color=t.temp_color(s.temperature))
        spark.configure(height=int(46 * t.scale))
        spark.pack(fill="x", expand=True, pady=(8, 0))
        tk.Label(right, text="temperature history", bg=t["surface"],
                 fg=t["text_dim"], font=t.f_tiny).pack()

        self.title.configure(text=f"{s.name.upper()} — {self._elide(s.model or s.device, 40)}")
        self.health_badge.configure(
            text=s.status_word().upper(),
            bg=t.health_color(s.overall_health),
            fg=t["accent_text" if not t.is_dark else "surface"])
        # badge fg: dark text on colored bg
        self.health_badge.configure(fg="#10141c")

        # ---- "What's wrong" panel: plain-English problem list
        probs = s.problems(self.app.cfg.get("warn_temp_c", 45),
                           self.app.cfg.get("crit_temp_c", 55))
        row_hint = 1
        if probs:
            pframe = tk.Frame(body, bg=t["surface"], highlightbackground=t.health_color(s.overall_health),
                              highlightthickness=1)
            pframe.grid(row=1, column=0, columnspan=3, sticky="ew",
                        padx=pad, pady=(0, 8))
            tk.Label(pframe, text="What's wrong with this drive",
                     bg=t["surface"], fg=t.health_color(s.overall_health),
                     font=t.f_h2, anchor="w").pack(fill="x", padx=pad,
                                                   pady=(pad, 2))
            for headline, detail in probs:
                pl = tk.Label(pframe, text="• " + headline, bg=t["surface"],
                              fg=t["text"], font=t.f_body_b, anchor="w")
                pl.pack(fill="x", padx=pad)
                dl = tk.Label(pframe, text=detail, bg=t["surface"],
                              fg=t["text_dim"], font=t.f_small, anchor="w",
                              wraplength=620, justify="left")
                dl.pack(fill="x", padx=(pad + 14, pad))
            tk.Frame(pframe, bg=t["surface"], height=4).pack()
            row_hint = 2
        elif not s.error:
            ok = tk.Label(body, text="✓ No problems detected — all monitored "
                          "SMART values are within normal range.",
                          bg=t["bg"], fg=t["ok"], font=t.f_body, anchor="w")
            ok.grid(row=1, column=0, columnspan=3, sticky="w", padx=pad,
                    pady=(0, 4))
            row_hint = 2

        # ---- attribute table
        tk.Label(body, text="SMART attributes", bg=t["bg"], fg=t["text"],
                 font=t.f_h2, anchor="w").grid(
            row=row_hint, column=0, columnspan=3, sticky="w", padx=pad,
            pady=(0, 4))
        table = tk.Frame(body, bg=t["surface"], highlightbackground=t["border"],
                         highlightthickness=1)
        table.grid(row=row_hint + 1, column=0, columnspan=3, sticky="ew", padx=pad)
        table.columnconfigure(1, weight=1)
        headers = ["ID", "Attribute", "Value", "Worst", "Thresh", "Raw"]
        for c, htxt in enumerate(headers):
            tk.Label(table, text=htxt, bg=t["surface2"], fg=t["text_dim"],
                     font=t.f_small_b, padx=8, pady=6, anchor="w").grid(
                row=0, column=c, sticky="ew")
        if s.error:
            tk.Label(table, text=s.error, bg=t["surface"], fg=t["warn"],
                     font=t.f_body, padx=10, pady=12, anchor="w").grid(
                row=1, column=0, columnspan=6, sticky="w")
        elif not s.attrs:
            txt = ("This NVMe drive reports health via its controller - see the "
                   "fields above." if s.is_nvme() else
                   "No SMART attribute table was returned by smartctl.")
            tk.Label(table, text=txt, bg=t["surface"], fg=t["text_dim"],
                     font=t.f_body, padx=10, pady=12, anchor="w",
                     wraplength=560, justify="left").grid(
                row=1, column=0, columnspan=6, sticky="w")
        else:
            for i, a in enumerate(sorted(s.attrs, key=lambda x: x.aid)):
                r = i + 1
                bg = t["surface"] if i % 2 == 0 else t["surface2"]
                fg = t["bad"] if a.failing else t["text"]
                vals = [a.id_str, a.name.replace("_", " "),
                        str(a.value), str(a.worst), str(a.thresh) or "—",
                        a.raw_str]
                for c, v in enumerate(vals):
                    lblf = t.f_mono_s if c in (0, 5) else t.f_small
                    tk.Label(table, text=v, bg=bg, fg=fg, font=lblf,
                             padx=8, pady=3, anchor="w").grid(
                        row=r, column=c, sticky="ew")
        # ---- footer note
        ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(s.measured_at))
        tk.Label(body, text=f"Last polled {ts} · smartctl {self.app.smartctl_version}",
                 bg=t["bg"], fg=t["text_dim"], font=t.f_tiny, anchor="w").grid(
            row=row_hint + 2, column=0, columnspan=3, sticky="w", padx=pad,
            pady=(6, 0))

    @staticmethod
    def _hours(h):
        if h is None:
            return "—"
        if h >= 8760:
            return f"{h:,} h ({h/8760:.1f} yr)"
        return f"{h:,} h"

    @staticmethod
    def _elide(s, n):
        return s if len(s) <= n else s[: n - 1] + "…"


# ============================================================ settings panel
class SettingsPanel(tk.Toplevel):
    """Modal-ish settings window (theme, accent, scale, density, units...)."""

    def __init__(self, app: "App"):
        self.app = app
        self.theme = app.theme
        super().__init__(app.root)
        self.title("Settings — DiskWise")
        self.configure(bg=self.theme["bg"])
        self.transient(app.root)
        self.resizable(False, False)
        self._build()
        self.geometry(f"+{app.root.winfo_rootx() + 60}+{app.root.winfo_rooty() + 60}")
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ------------------------------------------------------------------
    def _build(self):
        t = self.theme
        pad = t.pad_px(16)
        outer = tk.Frame(self, bg=t["bg"])
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        row = 0

        tk.Label(outer, text="Settings", bg=t["bg"], fg=t["text"],
                 font=t.f_h1).grid(row=row, column=0, sticky="w", padx=pad,
                                   pady=(pad, 6))
        row += 1

        def section(title):
            nonlocal row
            tk.Label(outer, text=title, bg=t["bg"], fg=t["accent"],
                     font=t.f_h2).grid(row=row, column=0, sticky="w",
                                       padx=pad, pady=(10, 4))
            row += 1

        def row_frame():
            nonlocal row
            f = tk.Frame(outer, bg=t["bg"])
            f.grid(row=row, column=0, sticky="ew", padx=pad, pady=3)
            row += 1
            return f

        # ---------------- Appearance
        section("Appearance")
        f = row_frame()
        f.columnconfigure(1, weight=1)
        tk.Label(f, text="Theme", bg=t["bg"], fg=t["text"], font=t.f_body
                 ).grid(row=0, column=0, sticky="w", pady=3)
        self.theme_var = tk.StringVar(value=t.name)
        cb = self._styled_combobox(
            f, self.theme_var, [THEMES[k]["label"] for k in THEME_ORDER],
            width=18)
        cb.grid(row=0, column=1, sticky="e")
        self.theme_var.trace_add("write", self._on_theme)

        f = row_frame()
        f.columnconfigure(1, weight=1)
        tk.Label(f, text="Accent color", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.accent_canvas = tk.Canvas(f, width=120, height=26,
                                       bg=t["surface"], highlightthickness=1,
                                       highlightbackground=t["border"],
                                       cursor="hand2")
        self.accent_canvas.grid(row=0, column=1, sticky="e")
        self.accent_canvas.bind("<Button-1>", self._pick_accent)
        self._draw_accent()

        f = row_frame()
        f.columnconfigure(1, weight=1)
        tk.Label(f, text="Font", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.font_var = tk.StringVar(value=t.font_family)
        fams = sorted(set(tkfont.families()))
        known = [x for x in fams if x in ("Segoe UI", "Inter", "Roboto", "Ubuntu",
                                          "Cantarell", "Noto Sans", "DejaVu Sans",
                                          "Arial", "Helvetica", "Verdana", "Tahoma",
                                          "Consolas", "Monospace", "DejaVu Sans Mono")]
        fams = known + [x for x in fams if x not in set(known)]
        cbf = self._styled_combobox(f, self.font_var, fams[:200], width=18)
        cbf.grid(row=0, column=1, sticky="e")
        self.font_var.trace_add("write", self._on_font)

        f = row_frame()
        f.columnconfigure(0, weight=1)
        scale_cfg = float(self.app.cfg["ui_scale"] or 0)
        scale_txt = ("auto" if scale_cfg <= 0
                     else f"{scale_cfg:.2f}×")
        tk.Label(f, text=f"UI scale  ({scale_txt}, effective {self.app.theme.scale:.2f}×)",
                 bg=t["bg"], fg=t["text"], font=t.f_body,
                 name="scale_lbl").grid(row=0, column=0, sticky="w", pady=3)
        self.scale_var = tk.DoubleVar(value=scale_cfg if scale_cfg > 0
                                      else self.app.theme.scale)
        sc = tk.Scale(f, from_=0.75, to=1.5, resolution=0.05, orient="horizontal",
                      variable=self.scale_var, showvalue=False, length=150,
                      bg=t["bg"], fg=t["text"], troughcolor=t["surface2"],
                      highlightthickness=0, bd=0, activebackground=t["accent"],
                      command=self._on_scale)
        sc.grid(row=0, column=1, sticky="e")

        f = row_frame()
        f.columnconfigure(1, weight=1)
        tk.Label(f, text="Density", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.density_var = tk.StringVar(value=self.app.cfg["density"])
        self._styled_combobox(f, self.density_var, ["compact", "comfortable", "spacious"],
                              width=18).grid(row=0, column=1, sticky="e")
        self.density_var.trace_add("write", self._on_density)

        # ---------------- Monitoring
        section("Monitoring")
        f = row_frame()
        f.columnconfigure(1, weight=1)
        tk.Label(f, text="Update interval", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.interval_var = tk.StringVar(value=f"{self.app.cfg['update_interval']} s")
        self._styled_combobox(f, self.interval_var,
                              ["2 s", "3 s", "5 s", "10 s", "30 s", "60 s"],
                              width=18).grid(row=0, column=1, sticky="e")
        self.interval_var.trace_add("write", self._on_interval)

        f = row_frame()
        f.columnconfigure(1, weight=1)
        tk.Label(f, text="Temperature unit", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.unit_var = tk.StringVar(value=self.app.cfg["temperature_unit"])
        self._styled_combobox(f, self.unit_var, ["C", "F"], width=18).grid(
            row=0, column=1, sticky="e")
        self.unit_var.trace_add("write", self._on_unit)

        f = row_frame()
        f.columnconfigure(1, weight=1)
        tk.Label(f, text="Sort drives by", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.sort_var = tk.StringVar(value=self.app.cfg["sort_drives"])
        self._styled_combobox(
            f, self.sort_var,
            ["problems", "health", "temp", "model", "name", "capacity"],
            width=18).grid(row=0, column=1, sticky="e")
        self.sort_var.trace_add("write", self._on_sort)

        f = row_frame()
        tk.Label(f, text="Warn at (°C)", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.warn_var = tk.StringVar(value=str(self.app.cfg["warn_temp_c"]))
        self._entry(f, self.warn_var).grid(row=0, column=1, sticky="e")
        self.warn_var.trace_add("write", self._on_thresholds)

        f = row_frame()
        tk.Label(f, text="Critical at (°C)", bg=t["bg"], fg=t["text"],
                 font=t.f_body).grid(row=0, column=0, sticky="w", pady=3)
        self.crit_var = tk.StringVar(value=str(self.app.cfg["crit_temp_c"]))
        self._entry(f, self.crit_var).grid(row=0, column=1, sticky="e")
        self.crit_var.trace_add("write", self._on_thresholds)

        # ---------------- toggles
        section("Behavior")
        for label, key in [
            ("Refresh on startup", "refresh_on_startup"),
            ("Check for updates on launch", "check_updates_on_start"),
            ("Demo mode (fake drives)", "demo_mode"),
        ]:
            f = row_frame()
            f.columnconfigure(0, weight=1)
            tk.Label(f, text=label, bg=t["bg"], fg=t["text"],
                     font=t.f_body).grid(row=0, column=0, sticky="w", pady=2)
            var = tk.BooleanVar(value=bool(self.app.cfg[key]))
            chk = tk.Checkbutton(
                f, variable=var, command=lambda k=key, v=var: self._on_toggle(k, v),
                bg=t["bg"], fg=t["text"], activebackground=t["bg"],
                activeforeground=t["accent"], selectcolor=t["surface2"],
                highlightthickness=0, bd=0, cursor="head2" if False else "hand2")
            chk.grid(row=0, column=1, sticky="e")

        # ---------------- hidden drives
        section("Hidden drives")
        self._hidden_frame = row_frame()
        self._hidden_frame.columnconfigure(0, weight=1)
        self._render_hidden()

        # ---------------- footer
        f = row_frame()
        f.columnconfigure(0, weight=1)
        tk.Label(f, text=f"DiskWise {VERSION} · config at\n{cfgmod.config_path()}",
                 bg=t["bg"], fg=t["text_dim"], font=t.f_tiny, justify="left"
                 ).grid(row=0, column=0, sticky="w", pady=(8, 0))
        b = tk.Button(f, text="Reset to defaults", command=self._reset,
                      bg=t["surface2"], fg=t["text"], relief="flat", bd=0,
                      activebackground=t["surface"], activeforeground=t["accent"],
                      font=t.f_small, padx=12, pady=5, cursor="hand2")
        b.grid(row=0, column=1, sticky="e", pady=(8, 0))
        row += 1
        tk.Frame(outer, bg=t["bg"], height=pad).grid(row=row, column=0)

    def _render_hidden(self):
        """List hidden drives with Unhide buttons; empty-state text if none.

        Identities are serial numbers (or WWN/device fallback), so hiding
        sticks across replug and drive-letter changes - a hidden USB
        drive stays hidden when it comes back.
        """
        t = self.theme
        for w in self._hidden_frame.winfo_children():
            w.destroy()
        hidden = [str(x) for x in (self.app.cfg.get("hidden_ids") or [])]
        if not hidden:
            tk.Label(self._hidden_frame,
                     text="No hidden drives. Hide a drive with the ⨯ on its "
                          "card.", bg=t["bg"], fg=t["text_dim"],
                     font=t.f_small, anchor="w").grid(row=0, column=0,
                                                      sticky="w", pady=2)
            return
        for i, ident in enumerate(hidden):
            known = self.app.monitor.known_serials.get(ident, {})
            label = known.get("model") or ident
            name = known.get("name", "")
            shown = f"{name} — {label}" if name and name != label else label
            tk.Label(self._hidden_frame, text=self._elide_str(shown, 46),
                     bg=t["bg"], fg=t["text"], font=t.f_small, anchor="w",
                     ).grid(row=i, column=0, sticky="w", pady=2)
            ub = tk.Label(self._hidden_frame, text="Unhide", bg=t["surface2"],
                          fg=t["accent"], font=t.f_small, padx=8, pady=2,
                          cursor="hand2")
            ub.grid(row=i, column=1, sticky="e")
            ub.bind("<Button-1>",
                    lambda e=None, idt=ident: self._unhide(idt))

    def _unhide(self, ident: str):
        self.app.unhide_drive(ident)
        self._render_hidden()

    @staticmethod
    def _elide_str(s: str, n: int) -> str:
        s = s.strip()
        return s if len(s) <= n else s[: n - 1] + "…"

    # ------------------------------------------------------------------ helpers
    def _styled_combobox(self, parent, var, values, width=16):
        t = self.theme
        cb = ttk_combobox(parent, textvariable=var, values=values, width=width,
                          state="readonly", theme=t)
        return cb

    def _entry(self, parent, var, width=8):
        t = self.theme
        e = tk.Entry(parent, textvariable=var, width=width, bg=t["surface"],
                     fg=t["text"], insertbackground=t["text"], relief="flat",
                     highlightthickness=1, highlightbackground=t["border"],
                     highlightcolor=t["accent"], font=t.f_body)
        return e

    def _draw_accent(self):
        t = self.theme
        c = self.accent_canvas
        c.delete("all")
        w, h = 120, 26
        c.create_rectangle(0, 0, w, h, fill=t["surface"], outline="")
        # swatches
        presets = ["#4cc2ff", "#7ec8ff", "#3ddc84", "#ffb454", "#ff5f6d",
                   "#ff86c8", "#b388ff", "#00e5c3"]
        n = len(presets)
        cw = w / n
        for i, col in enumerate(presets):
            c.create_rectangle(i * cw, 0, (i + 1) * cw - 1, h - 12, fill=col,
                               outline="")
        # current accent block under swatches
        c.create_rectangle(0, h - 11, w, h, fill=t["accent"], outline="")
        c.create_text(w / 2, h - 6, text="custom accent", fill=t["accent_text"],
                      font=t.f_tiny)
        c.bind("<Button-1>", self._pick_accent)

    def _pick_accent(self, _e=None):
        t = self.theme
        # cycle preset swatches by click position, or open a color picker
        from tkinter import colorchooser
        try:
            col = colorchooser.askcolor(parent=self, initialcolor=t["accent"])[1]
        except Exception:
            col = None
        if col:
            self.app.apply_settings({"accent": col})

    def _on_theme(self, *_):
        label = self.theme_var.get()
        for k, v in THEMES.items():
            if v["label"] == label:
                self.app.apply_settings({"theme": k})
                return

    def _on_font(self, *_):
        self.app.apply_settings({"font_family": self.font_var.get()})

    def _on_scale(self, _v=None):
        self.app.apply_settings({"ui_scale": float(self.scale_var.get())},
                                restart_ui=False)

    def _on_density(self, *_):
        self.app.apply_settings({"density": self.density_var.get()})

    def _on_interval(self, *_):
        try:
            v = int(self.interval_var.get().split()[0])
        except ValueError:
            return
        self.app.apply_settings({"update_interval": v})

    def _on_unit(self, *_):
        self.app.apply_settings({"temperature_unit": self.unit_var.get()})

    def _on_sort(self, *_):
        self.app.apply_settings({"sort_drives": self.sort_var.get()})

    def _on_thresholds(self, *_):
        try:
            w = int(float(self.warn_var.get()))
            c = int(float(self.crit_var.get()))
        except ValueError:
            return
        self.app.apply_settings({"warn_temp_c": w, "crit_temp_c": c},
                                restart_ui=False)

    def _on_toggle(self, key, var):
        self.app.apply_settings({key: bool(var.get())})

    def _reset(self):
        self.app.apply_settings(dict(cfgmod.DEFAULTS))

    def _close(self):
        self.app.settings_win = None
        self.destroy()


def ttk_combobox(parent, textvariable, values, width, state="readonly", theme=None):
    """ttk.Combobox with a dark-ish style that follows the theme."""
    import tkinter.ttk as ttk
    style = ttk.Style(parent)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    if theme:
        t = theme
        style.configure("DW.TCombobox", fieldbackground=t["surface2"],
                        background=t["surface2"], foreground=t["text"],
                        arrowcolor=t["text_dim"], bordercolor=t["border"],
                        lightcolor=t["surface2"], darkcolor=t["surface2"],
                        insertcolor=t["text"], selectbackground=t["surface2"],
                        selectforeground=t["text"], troughcolor=t["surface2"])
        style.map("DW.TCombobox",
                  fieldbackground=[("readonly", t["surface2"])],
                  background=[("active", t["surface"])],
                  foreground=[("readonly", t["text"])])
        parent.option_add("*TCombobox*Listbox.background", t["surface2"])
        parent.option_add("*TCombobox*Listbox.foreground", t["text"])
        parent.option_add("*TCombobox*Listbox.selectBackground", t["accent"])
        parent.option_add("*TCombobox*Listbox.selectForeground", t["accent_text"])
        cb = ttk.Combobox(parent, textvariable=textvariable, values=values,
                          width=width, state=state, style="DW.TCombobox")
    else:
        cb = ttk.Combobox(parent, textvariable=textvariable, values=values,
                          width=width, state=state)
    return cb
