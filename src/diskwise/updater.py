"""In-app updater: check GitHub Releases, download, and apply updates.

Flow (all network work on a worker thread, UI updates via `root.after`):
  1. GET /repos/{owner}/{repo}/releases/latest  (no auth: public repo)
  2. Compare tag  v1.2.3  >  current version
  3. Offer the update; on confirm download the platform asset
     (DiskWise-win64.zip / DiskWise-linux64.zip) to the config dir.
  4. Apply in place:
       Windows exe: write a helper script that waits for this process to
                    exit, extracts the new DiskWise.exe from the zip,
                    replaces the old one, and relaunches it. The helper is
                    elevated via UAC (ShellExecuteW "runas") so updates
                    work when DiskWise lives in a protected folder, and
                    the relaunched app keeps admin rights (DiskWise always
                    wants admin for SMART access anyway).
       Python run:  extract zip over the app dir, restart interpreter.
       Linux exe:   same swap via an sh helper (root: re-exec with sudo).

The updater never runs arbitrary code from the release - it only swaps
files we downloaded. Downloads use TLS via urllib.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from . import VERSION, REPO_OWNER, REPO_NAME, USER_AGENT


class UpdateState:
    IDLE = "idle"
    CHECKING = "checking"
    AVAILABLE = "available"
    DOWNLOADING = "downloading"
    READY = "ready"
    UPTODATE = "uptodate"
    ERROR = "error"


def api_url(path: str) -> str:
    return f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/{path}"


def _get_json(url: str, timeout: float = 15) -> dict:
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _download(url: str, dest: Path, progress=None, timeout: float = 300) -> Path:
    """Stream a file to dest; progress(done, total) if length known."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(64 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done, total)
    return dest


def asset_platform_suffix() -> str:
    return "win64" if sys.platform == "win32" else "linux64"


def latest_release() -> dict | None:
    """Latest release dict or None (network/offline -> raise for caller)."""
    return _get_json(api_url("releases/latest"))


def pick_asset(release: dict) -> dict | None:
    """Choose the right asset for this platform from a release."""
    want = asset_platform_suffix()
    fallback = None
    for a in release.get("assets", []) or []:
        name = (a.get("name") or "").lower()
        if name.endswith(".zip") and want in name:
            return a
        if name.endswith(".zip") and not fallback:
            fallback = a
    return fallback


def version_tuple(v: str) -> tuple:
    v = (v or "").strip().lstrip("vV")
    parts = []
    for p in v.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            break
    return tuple(parts or [0])


def is_newer(remote: str, current: str = VERSION) -> bool:
    return version_tuple(remote) > version_tuple(current)


class Updater:
    """UI-facing updater object; one instance lives in the App."""

    def __init__(self, app):
        self.app = app
        self.state = UpdateState.IDLE
        self.release: dict | None = None
        self.asset: dict | None = None
        self.zip_path: Path | None = None
        self.error: str | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ check
    def check(self, on_done=None, force: bool = False):
        """Check for updates in background; on_done(state, release|error)."""
        if self._thread and self._thread.is_alive():
            return
        self.state = UpdateState.CHECKING
        self.error = None

        def work():
            try:
                rel = latest_release()
            except Exception as e:
                self.state = UpdateState.ERROR
                self.error = str(e)
                self._cb(on_done, UpdateState.ERROR, str(e))
                return
            tag = rel.get("tag_name") or ""
            if not is_newer(tag):
                self.state = UpdateState.UPTODATE
                self._cb(on_done, UpdateState.UPTODATE, rel)
                return
            asset = pick_asset(rel) or {}
            if not asset:
                self.state = UpdateState.ERROR
                self.error = "no matching asset for this platform"
                self._cb(on_done, UpdateState.ERROR, self.error)
                return
            self.release = rel
            self.asset = asset
            self.state = UpdateState.AVAILABLE
            self._cb(on_done, UpdateState.AVAILABLE, rel)

        self._thread = threading.Thread(target=work, name="dw-update", daemon=True)
        self._thread.start()

    def _cb(self, on_done, *a):
        if on_done:
            self.app.root.after(0, lambda: on_done(*a))

    # ------------------------------------------------------------------ download
    def download(self, on_progress=None, on_done=None):
        """Download the chosen asset; on_progress(done,total); on_done(ok, path|err)."""
        if not self.asset:
            on_done and self.app.root.after(
                0, lambda: on_done(False, "no asset"))
            return
        self.state = UpdateState.DOWNLOADING

        def work():
            url = self.asset.get("browser_download_url")
            name = self.asset.get("name") or "diskwise-update.zip"
            dest = Path(tempfile.gettempdir()) / name
            try:
                _download(url, dest, progress=on_progress)
                # sanity check: is it a real, non-empty zip with an exe?
                with zipfile.ZipFile(dest) as zf:
                    bad = zf.testzip()
                    if bad is not None:
                        raise ValueError(f"corrupt zip entry: {bad}")
                    names = zf.namelist()
                    if sys.platform == "win32":
                        if not any(n.lower().endswith("diskwise.exe")
                                   for n in names):
                            raise ValueError("zip contains no DiskWise.exe")
            except Exception as e:
                self.state = UpdateState.ERROR
                self.error = str(e)
                dest = Path(dest)
                if dest.exists():
                    try:
                        dest.unlink()
                    except OSError:
                        pass
                on_done and self.app.root.after(
                    0, lambda: on_done(False, str(e)))
                return
            self.zip_path = dest
            self.state = UpdateState.READY
            on_done and self.app.root.after(
                0, lambda: on_done(True, dest))

        threading.Thread(target=work, name="dw-download", daemon=True).start()

    # ------------------------------------------------------------------ apply
    def apply_and_restart(self):
        """Swap files & restart.  Different strategy per launch mode."""
        if not self.zip_path:
            return
        zpath = str(self.zip_path)
        if is_frozen():
            ok = apply_frozen_update(zpath)
            if not ok:
                # helper could not even be written: fall back to browser
                self.open_release_page()
            # on any path where we did not exit, restore button state
            return
        apply_source_update(zpath)

    def open_release_page(self):
        url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/releases/latest"
        open_browser(url)


def is_frozen() -> bool:
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def app_dir() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent  # src/diskwise -> root


def _extract_new_exe(zip_path: str, out_dir: Path) -> Path | None:
    """Pull DiskWise(.exe) out of the release zip; None if absent."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for info in zf.infolist():
                base = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                if base.lower() in ("diskwise.exe", "diskwise"):
                    dest = out_dir / base
                    with zf.open(info) as src, open(dest, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    return dest
    except (OSError, zipfile.BadZipFile):
        pass
    return None


def _run_elevated_windows(file: str, args: str) -> bool:
    """ShellExecuteW 'runas' - triggers UAC; True if launched."""
    try:
        import ctypes
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", file, args, None, 1)   # SW_SHOWNORMAL
        return ret > 32
    except Exception:
        return False


def apply_frozen_update(zip_path: str) -> bool:
    """PyInstaller onefile exe: swap the exe in place and relaunch.

    The running exe cannot overwrite itself, so a helper script does the
    swap after we exit. On Windows the helper runs elevated (UAC) so the
    swap works in Program Files-style locations, and it relaunches the
    new exe elevated too (DiskWise always wants admin for SMART).
    Returns True if the restart chain was started (caller should exit).
    """
    exe = Path(sys.executable).resolve()
    z = Path(zip_path).resolve()
    if not exe.parent:
        return False
    try:
        if sys.platform == "win32":
            script = exe.parent / "DiskWise-update.cmd"
            script.write_text(
                "@echo off\r\n"
                "setlocal\r\n"
                "rem wait for the old DiskWise.exe to fully exit\r\n"
                "timeout /t 3 /nobreak >nul\r\n"
                f'tar -xf "{z}" -C "{exe.parent}"\r\n'
                "if errorlevel 1 (\r\n"
                f'  mshta "javascript:alert(\'DiskWise update failed to extract the download. Please update manually from github.com/{REPO_OWNER}/{REPO_NAME}/releases\');window.close()"\r\n'
                "  exit /b 1\r\n"
                ")\r\n"
                f'start "" /b "{exe}"\r\n'
                f'del "{z}" >nul 2>&1\r\n'
                "del \"%~f0\" >nul 2>&1\r\n"
                "endlocal\r\n",
                encoding="utf-8", newline="\r\n")
            # Elevate the helper itself: UAC once, swap + relaunch both
            # run elevated, and the relaunched DiskWise keeps admin.
            if _run_elevated_windows("cmd.exe", f'/c "{script}"'):
                sys.exit(0)
            # UAC declined or unavailable: try unelevated (works when the
            # app dir is user-writable, e.g. a Desktop/Downloads install).
            subprocess.Popen(
                ["cmd", "/c", str(script)],
                creationflags=subprocess.CREATE_NO_WINDOW
                if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
                close_fds=True)
            sys.exit(0)
        else:
            script = exe.parent / "diskwise-update.sh"
            script.write_text(
                "#!/bin/sh\n"
                "sleep 2\n"
                f'python3 -c "import zipfile,sys; '
                f'zipfile.ZipFile(\'{z}\').extractall(\'{exe.parent}\')"\n'
                f'chmod +x "{exe}"\n'
                f'nohup "{exe}" >/dev/null 2>&1 &\n'
                f'rm -f "{z}"\n'
                'rm -f "$0"\n',
                encoding="utf-8")
            script.chmod(0o755)
            subprocess.Popen(["/bin/sh", str(script)],
                             start_new_session=True, close_fds=True)
            sys.exit(0)
    except OSError:
        return False
    return False


def apply_source_update(zip_path: str):
    """Running from source: extract over app dir and restart python."""
    z = Path(zip_path)
    root = app_dir()
    # extract to temp dir first, then copy over
    with tempfile.TemporaryDirectory(prefix="dwupd") as td:
        with zipfile.ZipFile(z) as zf:
            zf.extractall(td)
        src = Path(td)
        # zip may contain either files at root or a single top dir
        entries = list(src.iterdir())
        if len(entries) == 1 and entries[0].is_dir():
            src = entries[0]
        for p in src.rglob("*"):
            rel = p.relative_to(src)
            if rel.parts and rel.parts[0] in (".git", ".github", "docs"):
                continue
            target = root / rel
            if p.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(p, target)
                except OSError:
                    pass
    # restart
    args = [sys.executable, "-m", "diskwise"] if (root / "src" / "diskwise").exists() \
        else [sys.executable, str(root / "diskwise.py")]
    if os.environ.get("DW_DESKTOP_FILE"):
        args = ["sh", "-c", f'nohup {" ".join(args)} >/dev/null 2>&1 &']
    subprocess.Popen(args, start_new_session=(sys.platform != "win32"))
    sys.exit(0)


def open_browser(url: str):
    import webbrowser
    try:
        webbrowser.open(url)
    except Exception:
        pass


def check_and_notify_startup(app):
    """Called at launch when cfg check_updates_on_start is on."""
    up = app.updater

    def done(state, payload):
        if state == UpdateState.AVAILABLE:
            app.toast(
                f"Update available: {payload.get('tag_name')} — click ⤓ in the "
                "header to install.", kind="info")
        elif state == UpdateState.ERROR:
            pass  # silent on startup errors

    up.check(on_done=done)
