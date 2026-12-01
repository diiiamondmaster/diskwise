"""Theme engine: palettes, fonts, scaling.

Built-in themes: midnight (default), graphite, daylight, solarized, rosewood.
Every color can be overridden per-theme via the Settings panel; the current
choice is persisted by config.py.  All sizes derive from ui_scale + density
so the whole UI scales for HiDPI / accessibility / taste.
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font as tkfont

from . import config as cfgmod

# ------------------------------------------------------------------ palettes
THEMES: dict[str, dict] = {
    "midnight": {
        "label": "Midnight",
        "bg": "#0d1220",            # window background
        "surface": "#161d31",       # cards
        "surface2": "#1d2740",      # raised bits, table rows
        "border": "#2a3654",
        "text": "#e8edf8",
        "text_dim": "#8b96ad",
        "accent": "#4cc2ff",
        "accent_text": "#06121e",
        "ok": "#3ddc84",
        "warn": "#ffb454",
        "bad": "#ff5f6d",
        "shadow": "#080c16",
    },
    "graphite": {
        "label": "Graphite",
        "bg": "#141414",
        "surface": "#1e1e1e",
        "surface2": "#262626",
        "border": "#333333",
        "text": "#ececec",
        "text_dim": "#9a9a9a",
        "accent": "#7ec8ff",
        "accent_text": "#0c141c",
        "ok": "#5bd799",
        "warn": "#e8b64c",
        "bad": "#ef6060",
        "shadow": "#0a0a0a",
    },
    "daylight": {
        "label": "Daylight",
        "bg": "#eef1f6",
        "surface": "#ffffff",
        "surface2": "#f4f6fa",
        "border": "#d7dde8",
        "text": "#1c2433",
        "text_dim": "#5a6578",
        "accent": "#0a6cff",
        "accent_text": "#ffffff",
        "ok": "#12994f",
        "warn": "#b96e00",
        "bad": "#d32029",
        "shadow": "#c9d0dc",
    },
    "solarized": {
        "label": "Solarized",
        "bg": "#002b36",
        "surface": "#073642",
        "surface2": "#0a4652",
        "border": "#12454f",
        "text": "#eee8d5",
        "text_dim": "#93a1a1",
        "accent": "#268bd2",
        "accent_text": "#002b36",
        "ok": "#859900",
        "warn": "#b58900",
        "bad": "#dc322f",
        "shadow": "#001d24",
    },
    "rosewood": {
        "label": "Rosewood",
        "bg": "#17111a",
        "surface": "#221827",
        "surface2": "#2c1f33",
        "border": "#3d2b47",
        "text": "#f2e9f4",
        "text_dim": "#a895ae",
        "accent": "#ff86c8",
        "accent_text": "#241019",
        "ok": "#71d98b",
        "warn": "#e9b45c",
        "bad": "#f2607d",
        "shadow": "#100b13",
    },
}
THEME_ORDER = ["midnight", "graphite", "daylight", "solarized", "rosewood"]


class Theme:
    """Resolved theme: palette + accent override + fonts + scaled sizes."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.name = cfg.get("theme", "midnight")
        if self.name not in THEMES:
            self.name = "midnight"
        self.p = dict(THEMES[self.name])
        accent = cfg.get("accent", "") or ""
        if accent.startswith("#") and len(accent) == 7:
            try:
                tk_color_ok(accent)
                self.p["accent"] = accent
            except ValueError:
                pass
        self.scale = resolve_scale(cfg)
        density = cfg.get("density", "comfortable")
        pad = {"compact": 0.78, "comfortable": 1.0, "spacious": 1.3}[density] \
            if density in ("compact", "comfortable", "spacious") else 1.0
        self.pad = pad

        # -- fonts (picked once, reused everywhere) --------------------------
        fam = cfg.get("font_family") or ""
        if not fam:
            fam = pick_font_family()
        self.font_family = fam
        s = self.scale
        self.f_display = (fam, int(24 * s), "bold")     # hero numbers
        self.f_h1 = (fam, int(17 * s), "bold")
        self.f_h2 = (fam, int(13 * s), "bold")
        self.f_body = (fam, int(10 * s))
        self.f_body_b = (fam, int(10 * s), "bold")
        self.f_small = (fam, int(9 * s))
        self.f_small_b = (fam, int(9 * s), "bold")
        self.f_tiny = (fam, int(8 * s))
        self.f_mono = (mono_family(), int(10 * s))
        self.f_mono_s = (mono_family(), int(9 * s))

    # -------- convenience accessors
    def __getitem__(self, k: str) -> str:
        return self.p[k]

    @property
    def is_dark(self) -> bool:
        r, g, b = hex_rgb(self.p["bg"])
        return (r * 299 + g * 587 + b * 114) / 1000 < 128

    # -------- scaled paddings
    def pad_px(self, base: int) -> int:
        return max(2, int(base * self.pad * (0.9 + 0.1 * self.scale)))

    # -------- derived colors
    def mix(self, a: str, b: str, t: float) -> str:
        ar, ag, ab = hex_rgb(a)
        br, bg_, bb = hex_rgb(b)
        return "#%02x%02x%02x" % (
            int(ar + (br - ar) * t),
            int(ag + (bg_ - ag) * t),
            int(ab + (bb - ab) * t),
        )

    def with_alpha(self, color: str, alpha: float, on: str | None = None) -> str:
        """Simulate translucency by blending toward the background."""
        return self.mix(on or self.p["bg"], color, alpha)

    def health_color(self, overall: str) -> str:
        return {
            "healthy": self.p["ok"],
            "warning": self.p["warn"],
            "failing": self.p["bad"],
            "unknown": self.p["text_dim"],
        }.get(overall, self.p["text_dim"])

    def temp_color(self, temp_c: float | None) -> str:
        if temp_c is None:
            return self.p["text_dim"]
        warn = float(self.cfg.get("warn_temp_c", 45))
        crit = float(self.cfg.get("crit_temp_c", 55))
        if temp_c >= crit:
            return self.p["bad"]
        if temp_c >= warn:
            return self.p["warn"]
        return self.p["ok"] if temp_c > 0 else self.p["text_dim"]

    def score_color(self, score: int) -> str:
        if score >= 80:
            return self.p["ok"]
        if score >= 50:
            return self.p["warn"]
        return self.p["bad"]


# ------------------------------------------------------------------ helpers
def screen_dpi() -> float:
    """Real screen DPI if Tk is up, else 96. Windows DPI awareness must be
    enabled BEFORE the Tk root is created for this to report >96 on HiDPI."""
    try:
        import tkinter as tk
        root = tk._default_root
        if root is not None:
            return float(root.winfo_fpixels("1i"))
    except Exception:
        pass
    try:
        if sys.platform == "win32":
            from ctypes import windll
            dc = windll.user32.GetDC(0)
            dpi = windll.gdi32.GetDeviceCaps(dc, 88)  # LOGPIXELSX
            windll.user32.ReleaseDC(0, dc)
            if dpi:
                return float(dpi)
    except Exception:
        pass
    return 96.0


def resolve_scale(cfg: dict) -> float:
    """UI scale: explicit user setting wins; 0/auto derives from screen DPI.

    On a 150% Windows display this yields ~1.5 so fonts match the crisp
    system text instead of being rasterized small and stretched blurry.
    """
    try:
        v = float(cfg.get("ui_scale", 0) or 0)
    except (TypeError, ValueError):
        v = 0.0
    if v > 0:
        return min(1.75, max(0.75, v))
    dpi = screen_dpi()
    return min(1.75, max(0.85, round(dpi / 96.0, 2)))


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def tk_color_ok(h: str) -> None:
    int(h[1:3], 16); int(h[3:5], 16); int(h[5:7], 16)


_GOOD_FAMILIES = [  # preference order, checked against the OS
    ("Segoe UI", "win32"),
    ("San Francisco", None),
    ("Inter", None),
    ("Roboto", None),
    ("Ubuntu", None),
    ("Cantarell", None),
    ("Noto Sans", None),
    ("DejaVu Sans", None),
    ("Helvetica", None),
]


def pick_font_family() -> str:
    """Best available UI font for this OS (memoized)."""
    global _picked
    if _picked:
        return _picked
    import sys
    try:
        fams = set(tkfont.families())
    except Exception:
        fams = set()
    for fam, plat in _GOOD_FAMILIES:
        if plat and sys.platform != plat:
            continue
        if fam in fams:
            _picked = fam
            return fam
    if sys.platform == "win32":
        _picked = "Segoe UI"      # always present on Windows even pre-Tk-init
        return _picked
    _picked = "TkDefaultFont"     # resolved by Tk at use time
    return _picked


_picked: str | None = None


def mono_family() -> str:
    import sys
    if sys.platform == "win32":
        return "Consolas"
    return "DejaVu Sans Mono"
