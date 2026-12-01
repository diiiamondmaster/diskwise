"""Persistent user configuration for DiskWise (JSON, comments allowed).

Config lives in a platform-appropriate directory:
  Windows : %APPDATA%/DiskWise/config.json   (exe dir if APPDATA unwritable)
  Linux   : ~/.config/diskwise/config.json   (or $XDG_CONFIG_HOME)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import APP_NAME

# ---------------------------------------------------------------- defaults
DEFAULTS: dict = {
    "theme": "midnight",           # midnight | graphite | daylight | solarized | rosewood
    "accent": "#4cc2ff",           # any hex color; themes may override unless "custom"
    "font_family": "",             # "" = auto-pick per platform
    "ui_scale": 0,                 # 0 = auto (from screen DPI); else 0.75..1.5
    "density": "comfortable",      # compact | comfortable | spacious
    "update_interval": 5,          # seconds between drive polls
    "temperature_unit": "C",       # C | F
    "refresh_on_startup": True,
    "warn_temp_c": 45,             # temperature warning threshold (Celsius)
    "crit_temp_c": 55,             # temperature critical threshold (Celsius)
    "sparkline_points": 40,        # history points kept per drive
    "check_updates_on_start": False,
    "sort_drives": "model",        # model | name | temp | health | capacity | problems
    "demo_mode": False,            # use fake drives (no smartctl needed)
    "geometry": "",                # "WxH" remembered window size
    "maximized": False,
    "hidden_ids": [],              # hidden drive identities (serial / WWN / device)
}

_config_dir: Path | None = None
_cache: dict | None = None


def config_dir() -> Path:
    """Directory holding config + cached update downloads."""
    global _config_dir
    if _config_dir is not None:
        return _config_dir
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~/AppData/Roaming")
        d = Path(base) / APP_NAME
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        d = Path(base) / "diskwise"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        # portable / read-only home: fall back to a dot-folder next to the exe
        d = Path(sys.argv[0]).resolve().parent / ".diskwise"
        d.mkdir(parents=True, exist_ok=True)
    _config_dir = d
    return d


def config_path() -> Path:
    return config_dir() / "config.json"


def load() -> dict:
    """Load config merged over defaults (unknown keys kept, bad file ignored)."""
    global _cache
    if _cache is not None:
        return _cache
    cfg = dict(DEFAULTS)
    try:
        raw = config_path().read_text(encoding="utf-8")
        # strip //-style comments so users can annotate their config
        lines = []
        for ln in raw.splitlines():
            s = ln.strip()
            if s.startswith("//"):
                continue
            lines.append(ln)
        data = json.loads("\n".join(lines))
        if isinstance(data, dict):
            for k, v in data.items():
                if k == "hidden_ids":
                    # list-valued setting: keep as list of strings
                    if isinstance(v, (list, tuple)):
                        cfg[k] = [str(x) for x in v]
                    continue
                if k in DEFAULTS and v is not None:
                    try:
                        # coerce to the same type as the default
                        ref = DEFAULTS[k]
                        if isinstance(ref, bool):
                            cfg[k] = bool(v)
                        elif isinstance(ref, (int, float)) and not isinstance(ref, bool):
                            cfg[k] = type(ref)(v)
                        else:
                            cfg[k] = str(v)
                    except (TypeError, ValueError):
                        pass
                else:
                    cfg[k] = v          # future-proof: keep unknown keys
    except (OSError, ValueError):
        pass
    _cache = cfg
    return cfg


def save(cfg: dict) -> None:
    """Write config atomically (tmp + replace)."""
    global _cache
    _cache = dict(cfg)
    p = config_path()
    tmp = p.with_suffix(".tmp")
    try:
        tmp.write_text(
            json.dumps(cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        os.replace(tmp, p)
    except OSError:
        pass  # read-only location: settings stay for this session only


def set_value(key: str, value, cfg: dict | None = None) -> None:
    cfg = cfg if cfg is not None else load()
    cfg[key] = value
    save(cfg)
