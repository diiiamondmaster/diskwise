"""DiskWise application object: window, header, pages, background monitor.

Entry points:
  python -m diskwise          (needs src/ on sys.path - see launcher scripts)
  DiskWise.exe                (PyInstaller build; same code)
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk

from . import VERSION, APP_NAME
from . import config as cfgmod
from .drive import DriveSnapshot
from .smart import (DriveMonitor, is_elevated, elevation_hint, SmartctlError,
                    smartctl_path, install_smartmontools_windows)
from .theme import Theme, pick_font_family, THEMES, THEME_ORDER
from .updater import Updater, UpdateState, check_and_notify_startup, open_browser
from .widgets import Toast

from .ui import CardGridPage, DetailPage, SettingsPanel


def enable_hidpi() -> None:
    """Make Windows render at native DPI. MUST run before Tk() is created:
    Tk latches the process DPI awareness when it initializes, and after
    that point the OS keeps bitmap-stretching everything (the blurry/
    pixelated look) no matter what we do later. Per-monitor v2 when
    available, falling back to system-aware for older Windows.
    """
    if sys.platform != "win32":
        return
    try:
        from ctypes import windll
        try:
            windll.shcore.SetProcessDpiAwareness(2)     # PER_MONITOR_AWARE
        except OSError:
            try:
                windll.user32.SetProcessDPIAware()      # Vista fallback
            except OSError:
                pass
    except Exception:
        pass


def ensure_elevated(argv: list[str]) -> bool:
    """Windows: if not elevated, relaunch ourselves via UAC and exit.

    The PyInstaller exe carries a requireAdministrator manifest, so this
    only matters for source-mode runs (python -m diskwise) and as a
    safety net. Returns True if an elevated copy was launched (caller
    should exit); False if we are already elevated or the user declined
    (then the app keeps running with the elevation banner visible).
    """
    if sys.platform != "win32" or is_elevated():
        return False
    try:
        import ctypes
        if hasattr(sys, "frozen"):
            exe, params = sys.executable, " ".join(f'"{a}"' for a in argv)
        else:
            exe = sys.executable
            # run the module tree we came from
            params = (f'-m diskwise ' + " ".join(f'"{a}"' for a in argv)).strip()
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, params, None, 1)
        return ret > 32
    except Exception:
        return False


class App:
    def __init__(self, root: tk.Tk, cfg: dict | None = None, demo: bool = False):
        self.root = root
        self.cfg = cfg or cfgmod.load()
        if demo:
            self.cfg["demo_mode"] = True
        self.theme = Theme(self.cfg)
        self.snapshots: list[DriveSnapshot] = []
        self.snap_by_key: dict[str, DriveSnapshot] = {}
        self.settings_win: SettingsPanel | None = None
        self.smartctl_version = ""
        self._elevated = is_elevated()
        self._last_refresh = 0.0
        self._ui_queue = queue.Queue()   # worker -> UI thread messages
        self._update_btn = None
        self._update_menu = None
        self._poll_after_id = None
        self._status_lbl = None
        self._autocheck_done = False
        self._banner = None              # elevation / smartctl banner

        self._init_window()
        self._build_header()
        self._build_banner()
        self._build_pages()
        self.updater = Updater(self)
        self.toasts = Toast(root)

        # monitor callback runs on worker thread -> push to a queue that the
        # UI thread drains; calling root.after() from a worker is unsafe on
        # some Tk builds (deadlocks / dropped events under load).
        self.monitor = DriveMonitor(
            self.cfg,
            on_refresh=lambda snaps, err: self._ui_queue.put((snaps, err)))
        self._drain_queue()
        if self.cfg.get("refresh_on_startup", True) or demo:
            self.monitor.start()
        self._schedule_rescan()

    def _drain_queue(self):
        """Move worker-thread results onto the UI thread (thread-safe)."""
        try:
            while True:
                snaps, err = self._ui_queue.get_nowait()
                try:
                    self._on_data(snaps, err)
                except Exception:
                    # a raise here would kill this after-chain forever;
                    # log and keep the app alive instead
                    import traceback
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.root.after(120, self._drain_queue)

    # ================================================================ window
    def _init_window(self):
        self.root.title(f"{APP_NAME} — drive health")
        self.root.configure(bg=self.theme["bg"])
        minw, minh = 560, 420
        try:
            self.root.minsize(minw, minh)
        except tk.TclError:
            pass
        geo = self.cfg.get("geometry") or ""
        if geo:
            try:
                self.root.geometry(geo)
            except tk.TclError:
                pass
        else:
            self.root.geometry("1180x760")
        if self.cfg.get("maximized"):
            try:
                self.root.state("zoomed")
            except tk.TclError:
                self.root.wm_attributes("-zoomed", True)
        # remember window size on close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # remember size on resize (debounced)
        self.root.bind("<Configure>", self._on_root_configure)

    def _on_root_configure(self, e=None):
        if e is not None and e.widget is self.root and str(getattr(e, "type", "")) == "22":
            geo = f"{e.width}x{e.height}"
            if geo != self.cfg.get("geometry"):
                self.cfg["geometry"] = geo
                self._geo_save_at = getattr(self, "_geo_save_at", 0)
                if time.time() - self._geo_save_at > 3:
                    self._geo_save_at = time.time()
                    cfgmod.save(self.cfg)

    # ================================================================ header
    def _build_header(self):
        t = self.theme
        pad = t.pad_px(16)
        self.header = tk.Frame(self.root, bg=t["surface"])
        self.header.pack(fill="x", side="top")
        inner = tk.Frame(self.header, bg=t["surface"])
        inner.pack(fill="x", padx=pad, pady=t.pad_px(9))
        inner.columnconfigure(1, weight=1)

        # logo: drawn glyph in a rounded tile
        logo = tk.Canvas(inner, width=int(30 * t.scale), height=int(30 * t.scale),
                         bg=t["surface"], highlightthickness=0)
        logo.grid(row=0, column=0, padx=(0, 10))
        d = 30 * t.scale
        logo.create_oval(0, 0, d, d, fill=t["accent"], outline="")
        logo.create_text(d / 2, d / 2, text="◉", fill=t["accent_text"],
                         font=(t.font_family, int(13 * t.scale), "bold"))
        # title + subtitle
        tt = tk.Frame(inner, bg=t["surface"])
        tt.grid(row=0, column=1, sticky="w")
        tk.Label(tt, text=APP_NAME, bg=t["surface"], fg=t["text"],
                 font=t.f_h1).pack(anchor="w")
        self._status_lbl = tk.Label(tt, text="Starting…", bg=t["surface"],
                                    fg=t["text_dim"], font=t.f_tiny)
        self._status_lbl.pack(anchor="w")
        # right side buttons
        btns = tk.Frame(inner, bg=t["surface"])
        btns.grid(row=0, column=2, sticky="e")

        def hbutton(text, tip, cmd):
            b = tk.Label(btns, text=text, bg=t["surface2"], fg=t["text"],
                         font=t.f_body, padx=t.pad_px(11), pady=t.pad_px(6),
                         cursor="hand2")
            b.pack(side="left", padx=(6, 0))
            b.bind("<Button-1>", lambda e=None: cmd())
            b.bind("<Enter>", lambda e=None: b.configure(bg=t["surface"], fg=t["accent"]))
            b.bind("<Leave>", lambda e=None: b.configure(bg=t["surface2"], fg=t["text"]))
            from .widgets import Tooltip
            Tooltip(b, tip, t)
            return b

        self._btn_refresh = hbutton("↻ Refresh", "Poll every drive now",
                                    self.refresh_now)
        self._btn_settings = hbutton("⚙ Settings", "Themes, fonts, intervals",
                                     self.open_settings)
        self._btn_update = hbutton("⤓ Update", "Check GitHub for a new version",
                                   self.check_updates_clicked)
        self._btn_update.configure(fg=t["accent"])

    # ================================================================ banner
    def _build_banner(self):
        """Action banner under the header: missing smartctl (with install
        button, Tiny11-friendly - no winget needed) or not-elevated hint
        (with Restart as Administrator). Hidden when everything is fine."""
        t = self.theme
        self._banner = tk.Frame(self.root, bg=t["surface2"])
        # contents built on demand in _update_banner

    def _update_banner(self):
        t = self.theme
        b = self._banner
        for w in b.winfo_children():
            w.destroy()
        demo = bool(self.cfg.get("demo_mode"))
        missing = getattr(self.monitor, "smartctl_missing", False) and not demo

        if missing:
            msg = tk.Label(
                b, text="smartmontools is not installed — DiskWise needs it "
                        "to read drive health. ", bg=t["surface2"], fg=t["text"],
                font=t.f_body)
            msg.pack(side="left", padx=(t.pad_px(14), 4), pady=t.pad_px(6))
            if sys.platform == "win32":
                act = tk.Label(b, text="Install smartmontools", bg=t["accent"],
                               fg=t["accent_text"], font=t.f_body_b,
                               padx=t.pad_px(10), pady=t.pad_px(4), cursor="hand2")
            else:
                act = tk.Label(
                    b, text="sudo apt install smartmontools", bg=t["accent"],
                    fg=t["accent_text"], font=t.f_body_b,
                    padx=t.pad_px(10), pady=t.pad_px(4), cursor="hand2")
            act.pack(side="left", pady=t.pad_px(6))
            if sys.platform == "win32":
                act.bind("<Button-1>", lambda e=None: self._install_smartctl())
            from .widgets import Tooltip
            Tooltip(act, "Downloads and runs the official smartmontools "
                         "installer (no winget needed)", t)
            b.pack(fill="x", side="top")
            return

        if not self._elevated and not demo and sys.platform == "win32":
            msg = tk.Label(
                b, text="Not running as Administrator — most drives will not "
                        "report SMART data. ", bg=t["surface2"], fg=t["text"],
                font=t.f_body)
            msg.pack(side="left", padx=(t.pad_px(14), 4), pady=t.pad_px(6))
            act = tk.Label(b, text="Restart as Administrator", bg=t["accent"],
                           fg=t["accent_text"], font=t.f_body_b,
                           padx=t.pad_px(10), pady=t.pad_px(4), cursor="hand2")
            act.pack(side="left", pady=t.pad_px(6))
            act.bind("<Button-1>", lambda e=None: self._restart_elevated())
            from .widgets import Tooltip
            Tooltip(act, "Relaunch DiskWise with admin rights via UAC", t)
            b.pack(fill="x", side="top")
            return

        b.pack_forget()

    def _install_smartctl(self):
        """Windows: download + silent-install smartmontools from the official
        release. Works on Tiny11 (no winget dependency)."""
        t = self.theme
        btn = None
        for w in self._banner.winfo_children():
            if w.cget("text") == "Install smartmontools":
                btn = w
        if btn:
            btn.configure(text="Installing…", cursor="watch")

        def progress(msg):
            if btn:
                btn.configure(text=msg)

        def work():
            ok, msg = install_smartmontools_windows(progress=progress)
            self.root.after(0, lambda: self._install_done(ok, msg))

        threading.Thread(target=work, name="dw-sm-install", daemon=True).start()

    def _install_done(self, ok: bool, msg: str):
        if ok:
            self.toast("smartmontools installed — scanning drives…", "ok")
            # rescan now with the new smartctl
            self.monitor._scan_at = 0.0
            self.monitor.drives_meta = []
            self.monitor.refresh_now()
            self._update_banner()
        else:
            self.toast(msg, "bad", 6000)
            self._update_banner()

    def _restart_elevated(self):
        """Windows UAC elevation: relaunch the current executable elevated."""
        argv = list(sys.argv[1:])
        if ensure_elevated(argv):
            self._on_close()   # exit the non-elevated instance
            return
        self.toast("Elevation was cancelled - SMART data may be limited.",
                   "warn", 5000)

    # ================================================================ pages
    def _build_pages(self):
        self.grid_page = CardGridPage(self.root, self)
        self.grid_page.pack(fill="both", expand=True)
        self.detail_page = DetailPage(self.root, self)
        self.detail_page.pack(fill="both", expand=True)
        self.detail_page.pack_forget()

    # ================================================================ helpers
    def format_temp(self, c: float | None) -> tuple[str, float | None]:
        """(display string, celsius) honoring the temperature unit."""
        if c is None:
            return ("—", None)
        if self.cfg.get("temperature_unit") == "F":
            return (f"{(c * 9 / 5 + 32):.0f}°F", c)
        return (f"{c:.0f}°C", c)

    def toast(self, text: str, kind: str = "info", duration: int = 4200):
        if hasattr(self, "toasts") and self.toasts:
            self.toasts.show(text, self.theme, kind, duration)

    # ================================================================ hide/unhide
    def hidden_ids(self) -> set:
        return {str(x) for x in (self.cfg.get("hidden_ids") or [])}

    def hide_drive(self, snap: DriveSnapshot):
        ident = self.monitor.drive_identity(snap)
        hidden = list(self.hidden_ids())
        if ident not in hidden:
            hidden.append(ident)
        self.apply_settings({"hidden_ids": hidden}, restart_ui=False)
        self.monitor.refresh_now()
        self.toast(f"Hidden {snap.name} — undo in Settings → Hidden drives.",
                   "info")

    def unhide_drive(self, ident: str):
        hidden = [h for h in self.hidden_ids() if h != ident]
        self.apply_settings({"hidden_ids": hidden}, restart_ui=False)
        self.monitor.refresh_now()

    # ================================================================ data flow
    def _on_data(self, snaps: list[DriveSnapshot], err: str | None):
        """Worker results arrived (worker thread -> UI thread)."""
        self.snapshots = snaps
        self.snap_by_key = {s.key: s for s in snaps}
        self.grid_page.refresh()
        # detail page: only refresh if its drive still exists; if the
        # drive vanished (unplugged / hidden), fall back to the grid
        if self.detail_page.key:
            if self.detail_page.key in self.snap_by_key:
                self.detail_page.refresh()
            else:
                self.show_grid()
        self._update_banner()
        # header status line
        n_hidden = len(self.hidden_ids())
        if err:
            self._status_lbl.configure(text=err, fg=self.theme["warn"])
        else:
            n_ok = sum(1 for s in snaps if s.overall_health == "healthy")
            n_warn = sum(1 for s in snaps if s.overall_health == "warning")
            n_bad = sum(1 for s in snaps if s.overall_health == "failing")
            parts = [f"{len(snaps)} drive{'s' if len(snaps) != 1 else ''}"]
            if n_warn:
                parts.append(f"{n_warn} warning")
            if n_bad:
                parts.append(f"{n_bad} failing")
            if n_hidden:
                parts.append(f"{n_hidden} hidden")
            txt = " · ".join(parts)
            self._status_lbl.configure(
                text=txt, fg=self.theme["bad"] if n_bad else (
                    self.theme["warn"] if n_warn else self.theme["text_dim"]))
        # first data: toast if problems found
        if not self._autocheck_done:
            self._autocheck_done = True
            bad = [s for s in snaps if s.overall_health == "failing"]
            warn = [s for s in snaps if s.overall_health == "warning"]
            if bad:
                self.toast(f"⚠ {len(bad)} drive(s) failing: "
                           + ", ".join(s.name for s in bad), "bad", 6000)
            elif warn:
                self.toast(f"{len(warn)} drive(s) need attention: "
                           + ", ".join(s.name for s in warn), "warn", 6000)
            if self.cfg.get("check_updates_on_start"):
                check_and_notify_startup(self)
        self._last_refresh = time.time()

    def _schedule_rescan(self):
        pass  # DriveMonitor rescans devices every SCAN_CACHE_SECONDS

    def refresh_now(self):
        self._status_lbl.configure(text="Refreshing…",
                                   fg=self.theme["text_dim"])
        self.monitor.refresh_now()

    # ================================================================ navigation
    def open_detail(self, key: str):
        self.detail_page.show(key)

    def show_grid(self):
        self.detail_page.close()
        self.grid_page.pack(fill="both", expand=True)

    # ================================================================ settings
    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.focus_set()
            return
        self.settings_win = SettingsPanel(self)

    def apply_settings(self, changes: dict, restart_ui: bool = True):
        """Apply config changes; most require a UI restart to take effect."""
        rebuild_needed = any(k in changes for k in
                             ("theme", "accent", "font_family", "density",
                              "ui_scale", "warn_temp_c", "crit_temp_c",
                              "temperature_unit", "sort_drives"))
        self.cfg.update(changes)
        cfgmod.save(self.cfg)
        if restart_ui and rebuild_needed:
            self._restart_ui()

    def _restart_ui(self):
        """Rebuild the whole UI in place (theme/fonts/scale changed)."""
        for w in self.root.winfo_children():
            if w is self.header:
                continue
            w.destroy()
        self.theme = Theme(self.cfg)
        self._build_header_destroy_rebuild()
        self._build_banner()
        self._build_pages()
        if self.detail_page.key:
            self.detail_page.show(self.detail_page.key)
        self.grid_page.rebuild()
        self._on_data(self.snapshots, self.monitor.last_error)
        self._update_banner()
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.destroy()
            self.settings_win = None

    def _build_header_destroy_rebuild(self):
        self.header.destroy()
        self._build_header()

    # ================================================================ updates
    def check_updates_clicked(self):
        up = self.updater
        if up.state == UpdateState.READY:
            self._confirm_apply()
            return
        if up.state == UpdateState.DOWNLOADING:
            return
        if up.state == UpdateState.AVAILABLE:
            self._confirm_apply()      # second click starts the download
            return
        self._btn_update.configure(text="⤓ Checking…")

        def done(state, payload):
            t = self.theme
            if state == UpdateState.UPTODATE:
                self._btn_update.configure(text="⤓ Up to date", fg=t["ok"])
                self.toast(f"You're on the latest version ({VERSION}).", "ok")
                self._btn_update.after(4000, lambda: self._btn_update.configure(
                    text="⤓ Update", fg=self.theme["accent"]))
            elif state == UpdateState.AVAILABLE:
                self._btn_update.configure(
                    text=f"⤓ Install {payload.get('tag_name')}", fg=t["accent"])
                self.toast(
                    f"New version {payload.get('tag_name')} available — click "
                    "the button again to download & install.", "info", 7000)
                self._pending_release = payload
            elif state == UpdateState.ERROR:
                self._btn_update.configure(text="⤓ Update", fg=t["text"])
                self.toast(f"Update check failed: {payload}", "bad")

        up.check(on_done=done)

    def _confirm_apply(self):
        up = self.updater

        def on_dl_progress(done, total):
            pct = int(done * 100 / max(1, total))
            self._btn_update.configure(text=f"⤓ {pct}%")

        def on_dl_done(ok, result):
            if not ok:
                self._btn_update.configure(text="⤓ Update")
                self.toast(f"Download failed: {result}", "bad", 6000)
                return
            self._btn_update.configure(text="⤓ Restarting…")
            # give the user a beat to see it, then swap files & relaunch
            self.root.after(800, up.apply_and_restart)
            # if apply_and_restart returns (helper failed to start),
            # restore the button so the user can retry / use the browser
            def _maybe_restore():
                if up.state == UpdateState.READY:   # apply did not exit
                    self._btn_update.configure(text="⤓ Update")
                    self.toast("Could not start the updater helper - opening "
                               "the releases page instead.", "warn", 6000)
            self.root.after(4000, _maybe_restore)

        self._btn_update.configure(text="⤓ Downloading…")
        up.download(on_progress=on_dl_progress, on_done=on_dl_done)

    # ================================================================ lifecycle
    def _on_close(self):
        try:
            # persist window state
            try:
                self.cfg["maximized"] = self.root.state() == "zoomed"
            except tk.TclError:
                self.cfg["maximized"] = False
            cfgmod.save(self.cfg)
        finally:
            self.monitor.stop()
            self.root.destroy()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    demo = "--demo" in argv
    if "--version" in argv:
        print(f"{APP_NAME} {VERSION}")
        return 0
    if "--check-smartctl" in argv:
        try:
            exe = smartctl_path()
            print(f"smartctl found: {exe}")
            return 0
        except SmartctlError as e:
            print(str(e))
            return 1
    enable_hidpi()          # BEFORE Tk() - see docstring
    # Always-admin: if we somehow started unelevated on Windows, relaunch
    # elevated now (UAC prompt) instead of running without SMART access.
    if not demo and ensure_elevated(argv):
        return 0            # elevated copy took over; exit this instance
    root = tk.Tk()
    if demo:
        os.environ.setdefault("DW_DEMO_PROFILE", "mixed")
    app = App(root, demo=demo)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
