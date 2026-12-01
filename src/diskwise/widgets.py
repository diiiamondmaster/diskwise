"""Custom-drawn widgets: health ring gauge, temperature sparkline,
styled scrollbars and tooltips. Pure tkinter canvas work - no images,
so everything rescales crisply at any window size."""
from __future__ import annotations

import math
import tkinter as tk

from .theme import Theme, hex_rgb


class RingGauge(tk.Canvas):
    """Circular 270-degree gauge for the health score.

    The gauge re-draws itself whenever its size or the score changes;
    resize is bound to <Configure> so it stays crisp at any card size.
    """

    def __init__(self, master, theme: Theme, score: int = 100, color: str = "",
                 thickness: int = 7, **kw):
        self.theme = theme
        self.score = score
        self.color = color or theme.p["ok"]
        self.thickness = thickness
        super().__init__(master, bg=theme["surface"], highlightthickness=0, bd=0, **kw)
        self._anim_jobs = []
        self._drawn = None
        self.bind("<Configure>", lambda e=None: self._animate_to(self.score))
        self._animate_to(score)

    def set_score(self, score: int, color: str = ""):
        if color:
            self.color = color
        self.score = score
        self._animate_to(score)

    # ------------------------------------------------------------------ draw
    def _animate_to(self, target: float, current: float | None = None):
        for job in self._anim_jobs:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self._anim_jobs = []
        start = current if current is not None else self._drawn if self._drawn is not None else target
        self._drawn = self._drawn if self._drawn is not None else target
        steps = 12
        for i in range(1, steps + 1):
            t = i / steps
            v = start + (target - start) * (1 - (1 - t) ** 3)   # ease-out
            delay = int(i * 12)
            self._anim_jobs.append(self.after(delay, lambda v=v: self._draw_safe(v)))
        self._anim_jobs.append(self.after(int(steps * 12) + 15,
                                          lambda _e=None: self._draw_safe(target)))

    def _draw_safe(self, value: float):
        """Draw, tolerating the widget having been destroyed meanwhile."""
        try:
            self._draw(value)
        except tk.TclError:
            pass

    def destroy(self):
        for job in self._anim_jobs:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self._anim_jobs = []
        super().destroy()

    def _draw(self, value: float):
        self._drawn = value
        self.delete("all")
        w = max(10, self.winfo_width())
        h = max(10, self.winfo_height())
        self.configure(bg=self.theme["surface"])
        cx, cy = w / 2, h / 2 + h * 0.04
        r = min(w, h) / 2 - self.thickness - 2
        if r < 4:
            return
        a0 = 135          # degrees, Tk arc starts...
        span = 270
        # track
        self.create_arc(
            cx - r, cy - r, cx + r, cy + r, start=a0, extent=span,
            style=tk.ARC, outline=self.theme["border"], width=self.thickness)
        # value arc
        frac = max(0.0, min(1.0, value / 100.0))
        if frac > 0.003:
            self.create_arc(
                cx - r, cy - r, cx + r, cy + r, start=a0, extent=span * frac,
                style=tk.ARC, outline=self.color, width=self.thickness)
        # number in the middle
        fs = max(9, int(r * 0.62))
        self.create_text(
            cx, cy, text=str(int(round(value))), justify=tk.CENTER,
            fill=self.theme["text"], font=(self.theme.font_family, fs, "bold"))
        # caption
        self.create_text(
            cx, cy + r * 0.55, text="health", justify=tk.CENTER,
            fill=self.theme["text_dim"],
            font=(self.theme.font_family, max(7, int(r * 0.22))))


class Sparkline(tk.Canvas):
    """Rolling temperature history line with soft gradient fill."""

    def __init__(self, master, theme: Theme, data: list[float] | None = None,
                 color: str = "", height_scale: float = 1.0, **kw):
        self.theme = theme
        self.data = list(data or [])
        self.color = color or theme["accent"]
        self.height_scale = height_scale
        self._last_geom = None
        super().__init__(master, bg=theme["surface"], highlightthickness=0, bd=0, **kw)
        self.bind("<Configure>", lambda e=None: self.draw())
        self.draw()

    def set_data(self, data: list[float], color: str = ""):
        self.data = list(data)
        if color:
            self.color = color
        self.draw()

    def draw(self):
        self.delete("all")
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        self.configure(bg=self.theme["surface"])
        d = self.data
        # faint horizontal gridlines: reads as "chart", not "progress bar"
        if h >= 14:
            for gy in (h * 0.25, h * 0.5, h * 0.75):
                self.create_line(2, gy, w - 2, gy, fill=self.theme["border"],
                                 dash=(1, 4))
        if len(d) < 2:
            # single point: flat hint line so the card never looks broken
            mid = h * 0.6
            self.create_line(2, mid, w - 2, mid, fill=self.theme["border"],
                             dash=(2, 3))
            return
        lo = min(d)
        hi = max(d)
        if hi - lo < 1e-6:
            hi = lo + 1.0
        pad_v = (hi - lo) * 0.18 + 0.5
        lo -= pad_v
        hi += pad_v
        n = len(d)
        pts = []
        for i, v in enumerate(d):
            x = 2 + (w - 4) * i / (n - 1)
            y = (h - 3) - (h - 6) * (v - lo) / (hi - lo)
            pts.append((x, y))
        # smooth-ish: simple polyline is fine at card sizes
        line = [c for p in pts for c in p]
        # fill under the line
        poly = line + [pts[-1][0], h - 1, pts[0][0], h - 1]
        fill = self.theme.with_alpha(self.color, 0.22)
        self.create_polygon(poly, fill=fill, outline="")
        self.create_line(line, fill=self.color, width=1.6, smooth=True,
                         capstyle=tk.ROUND)
        # last point dot
        lx, ly = pts[-1]
        self.create_oval(lx - 2.2, ly - 2.2, lx + 2.2, ly + 2.2,
                         fill=self.color, outline="")


class Tooltip:
    """Tiny delayed tooltip bound to any widget."""

    def __init__(self, widget: tk.Widget, text_fn, theme: Theme, delay: int = 500):
        self.widget = widget
        self.text_fn = text_fn
        self.theme = theme
        self.delay = delay
        self._job = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._cancel()
        self._job = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None

    def _show(self):
        if self._tip or not self.text_fn:
            return
        try:
            if not self.widget.winfo_exists():
                return
            txt = self.text_fn() if callable(self.text_fn) else str(self.text_fn)
            if not txt:
                return
            x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 8
        except tk.TclError:
            return   # the widget died between scheduling and showing
        t = tk.Toplevel(self.widget)
        t.wm_overrideredirect(True)
        try:
            t.attributes("-topmost", True)
        except tk.TclError:
            pass
        f = tk.Frame(t, bg=self.theme["border"])
        f.pack(padx=1, pady=1)
        tk.Label(f, text=txt, bg=self.theme["surface2"], fg=self.theme["text"],
                 font=self.theme.f_small, justify=tk.LEFT,
                 padx=8, pady=5).pack()
        t.wm_geometry(f"+{x}+{y}")
        self._tip = t

    def _hide(self, _e=None):
        self._cancel()
        if self._tip:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None


class Toast:
    """Stacking in-app notifications (bottom-right corner of the window)."""

    def __init__(self, app_root):
        self.root = app_root
        self._frame = None
        self._stack: list[tk.Frame] = []

    def show(self, text: str, theme: Theme, kind: str = "info", duration: int = 4200):
        if self._frame is None:
            self._frame = tk.Frame(self.root, bg=self.root["bg"])
        color = {"info": theme["accent"], "ok": theme["ok"],
                 "warn": theme["warn"], "bad": theme["bad"]}.get(kind, theme["accent"])
        wrap = 300
        w = tk.Frame(self._frame, bg=color)
        inner = tk.Frame(w, bg=theme["surface2"])
        inner.pack(padx=1, pady=1, fill="both", expand=True)
        tk.Label(inner, text=text, bg=theme["surface2"], fg=theme["text"],
                 font=theme.f_small, wraplength=wrap, justify=tk.LEFT,
                 padx=12, pady=8).pack()
        w.pack(fill="x", padx=0, pady=(0, 6))
        self._stack.append(w)
        self._relayout()
        w.after(duration, lambda: self._dismiss(w))

    def _relayout(self):
        if self._frame is None:
            return
        # place stack at bottom-right; grows upward
        self._frame.update_idletasks()
        fw = self._frame.winfo_reqwidth()
        fh = self._frame.winfo_reqheight()
        W = self.root.winfo_width()
        H = self.root.winfo_height()
        self._frame.place(x=W - fw - 14, y=H - fh - 14, anchor="nw")

    def _dismiss(self, w: tk.Frame):
        if w in self._stack:
            self._stack.remove(w)
        try:
            w.destroy()
        except tk.TclError:
            pass
        self._relayout()


class AutoScrollbar(tk.Scrollbar):
    """Scrollbar that hides itself when not needed."""

    def set(self, first, last):
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.grid_remove()
        else:
            self.grid()
        super().set(first, last)
