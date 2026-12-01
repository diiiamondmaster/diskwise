"""smartctl wrapper: find drives, run queries, parse JSON/text output.

Design goals
------------
* Never blocks the UI: all smartctl calls happen from a worker thread.
* Works on Windows (pd0, pd1 ... via --scan-open) and Linux (/dev/sdX, nvme).
* Falls back to text parsing if smartctl is old (no --json).
* Carries each drive's -d directive from the scan into the query, with a
  -d auto retry, so USB bridges and odd controllers keep working.
* Fully deterministic demo mode so the UI can be tested and showcased
  without any physical drives (config "demo_mode" or --demo flag).
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import zlib
import time

from .drive import DriveSnapshot, SmartAttr

# ------------------------------------------------------------------ constants
SMARTCTL_HINT = "Install smartmontools 7.0+"

# smartmontools official Windows installer (works on x64; silent: /S).
# Used by the "Install smartmontools" button when winget is missing
# (Tiny11 and other de-bloated Windows builds often strip winget).
SMARTMONTOOLS_WIN_URL = (
    "https://github.com/smartmontools/smartmontools/releases/download/"
    "RELEASE_7_5/smartmontools-7.5.win32-setup.exe"
)

# normalized-value weight: how heavily each attr id counts in the score
SCORE_ATTRS = {
    5: 1.0,    # realloc
    187: 1.0,  # uncorrectable
    188: 0.7,  # command timeout
    196: 0.7,  # realloc events
    197: 1.0,  # pending
    198: 1.0,  # offline uncorrectable
    10: 0.4,   # spin retry
    171: 1.0,  # program fails (SSD)
    172: 1.0,  # erase fails (SSD)
    173: 0.6,  # wear leveling
    231: 0.8,  # SSD life left
    232: 0.6,  # endurance
    170: 0.8,  # reserved space
}

SCAN_CACHE_SECONDS = 30          # device list rarely changes

# -d directives we understand from --scan output and may pass through
_KNOWN_DIRECTIVES = {
    "ata", "nvme", "scsi", "sat", "sat+megaraid", "usbjmicron", "usbprolific",
    "usbsunplus", "usbcypress", "usbasm1352rj", "usbjmb39x", "aacraid",
    "megaraid", "cciss", "tw_cli", "tw9x0", "areca", "ata+p", "nvme+usb",
}


# ------------------------------------------------------------------ discovery
class SmartctlError(Exception):
    """smartctl missing or unusable."""

    def __init__(self, msg: str, missing: bool = False):
        super().__init__(msg)
        self.missing = missing          # True => smartctl binary not found


def smartctl_path(cfg: dict | None = None) -> str:
    """Locate smartctl; honors DW_SMARTCTL env override (testing/demo)."""
    env = os.environ.get("DW_SMARTCTL")
    if env:
        return env
    candidates = [
        "smartctl",
        "/usr/sbin/smartctl",
        "/usr/local/sbin/smartctl",
        "/sbin/smartctl",
    ]
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        lad = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            rf"{pf}\smartmontools\bin\smartctl.exe",
            rf"{pf86}\smartmontools\bin\smartctl.exe",
            rf"{lad}\Programs\smartmontools\bin\smartctl.exe",   # per-user install
            r"C:\ProgramData\chocolatey\bin\smartctl.exe",
            "smartctl.exe",                                        # anywhere on PATH
        ]
    for c in candidates:
        if shutil.which(c):
            return c
    raise SmartctlError(
        "smartctl not found. " + hint_for_platform(), missing=True
    )


def hint_for_platform() -> str:
    if sys.platform == "win32":
        return "Click \"Install smartmontools\" to install it automatically."
    return "Install smartmontools:  sudo apt install smartmontools   (or dnf/yum/pacman equivalent)"


def install_smartmontools_windows(progress=None) -> tuple[bool, str]:
    """Download + silently run the official smartmontools installer.

    Returns (ok, message). Runs the NSIS installer with /S (silent), then
    verifies smartctl is reachable. Designed for Tiny11 and other builds
    where winget is stripped or broken.
    """
    if sys.platform != "win32":
        return False, "only supported on Windows"
    import tempfile
    import urllib.request
    from . import USER_AGENT
    dest = os.path.join(tempfile.gettempdir(), "smartmontools-setup.exe")
    try:
        if progress:
            progress("downloading smartmontools…")
        req = urllib.request.Request(SMARTMONTOOLS_WIN_URL,
                                     headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = r.read(64 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(f"downloading smartmontools… {done * 100 // total}%")
        if progress:
            progress("running installer…")
        # NSIS silent install. Elevated context is required for Program Files;
        # if we are not elevated the installer still works but may install
        # per-user or pop UAC - we run it and let Windows handle it.
        subprocess.run([dest, "/S"], timeout=300, close_fds=True)
    except Exception as e:
        return False, f"install failed: {e}"
    # the installer adds itself to PATH for NEW processes; also probe the
    # default location directly for the current session
    time.sleep(2)
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    for c in (rf"{pf}\smartmontools\bin\smartctl.exe", "smartctl.exe"):
        if shutil.which(c):
            os.environ["DW_SMARTCTL"] = shutil.which(c)
            return True, "smartmontools installed"
    return False, ("installer ran but smartctl not found - "
                   "restart DiskWise after installation completes")


def is_elevated() -> bool:
    """True if the process has admin/root rights (SMART usually needs it)."""
    try:
        if sys.platform == "win32":
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:
        return False


def elevation_hint() -> str:
    if sys.platform == "win32":
        return "Run as Administrator to see full SMART data (right-click > Run as administrator)."
    return "Run with sudo (or enable smartctl via udev) to see full SMART data."


def _run(cmd: list[str], timeout: float = 20) -> subprocess.CompletedProcess:
    """Run smartctl; returns CompletedProcess with output/returncode."""
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        creationflags=(0x08000000 if sys.platform == "win32" else 0),  # CREATE_NO_WINDOW
    )


def _parse_scan_line(line: str) -> dict | None:
    """One line of `smartctl --scan[-open]` output -> meta dict (or None).

    Format:  '/dev/sda -d sat # /dev/sda, SATA device'
             'pd0 -d nvme # pd0, NVMe device'                (Windows)
             '# /dev/sdb -d ata # /dev/sdb, ATA device open failed: ...'
             ^ comment lines from --scan-open list REAL drives whose open
             failed (busy, permissions); parse them too so those drives
             are not silently dropped from the dashboard.
    """
    line = line.strip()
    if not line:
        return None
    if line.startswith("#"):
        line = line[1:].strip()
    parts = line.split()
    if len(parts) < 2:
        return None
    dev = parts[0]
    if not dev.startswith("/") and not dev.startswith("pd") \
            and not dev.startswith("sd") and not dev.startswith("nvme") \
            and not dev.startswith("hd") and not dev.startswith("csmi") \
            and not dev.startswith("tw") and not dev.startswith("st") \
            and not dev.startswith("sg"):
        return None
    directive = ""
    if len(parts) >= 3 and parts[1] == "-d":
        directive = parts[2].strip(",")
    # keep the exact directive for querying; normalize interface for the UI
    iface = directive if directive in _KNOWN_DIRECTIVES else ""
    if not iface:
        iface = "nvme" if "nvme" in line.lower() else "ata"
    return {
        "device": dev,
        "directive": directive,
        "name": _pretty_name(dev, iface),
        "interface": "nvme" if "nvme" in iface else "ata",
    }


def scan_drives(cfg: dict | None = None) -> list[dict]:
    """Return [{'device','name','interface','directive'}, ...].

    Runs BOTH `--scan-open` and `--scan` and merges the results. This is
    deliberate: `--scan-open` prints drives that failed to open as
    comment lines ('# /dev/sdb -d ata # ... open failed: ...') - those
    are real drives (e.g. busy or permission-blocked) and we want them,
    but a scan-open that returns only failures must not stop us from
    also collecting the full plain-scan list. Deduplication is by
    device name; scan-open's directives win because they come from a
    real open (more specific than scan's guess).
    Raises SmartctlError (missing=True) if smartctl is not installed.
    """
    exe = smartctl_path(cfg)
    out: list[dict] = []
    by_dev: dict[str, dict] = {}
    for flag in ("--scan-open", "--scan"):
        try:
            p = _run([exe, flag], timeout=20)
        except (subprocess.TimeoutExpired, OSError):
            continue
        text = (p.stdout or "") + (p.stderr or "")
        for line in text.splitlines():
            meta = _parse_scan_line(line)
            if not meta:
                continue
            dev = meta["device"]
            if dev not in by_dev:
                by_dev[dev] = meta
                out.append(meta)
            elif flag == "--scan-open" and meta.get("directive"):
                # scan-open opened it for real: trust its directive
                by_dev[dev]["directive"] = meta["directive"]
    # Windows fallback: probe physical-drive handles pd0..pd31 directly.
    # Without elevation smartctl often cannot open anything, and older
    # smartmontools did not list pd devices in scans at all.
    if sys.platform == "win32":
        for i in range(32):
            pdev = f"pd{i}"
            if any(m["device"].endswith(pdev) or pdev in m["device"]
                   for m in out):
                continue
            try:
                p = _run([exe, "-i", "-d", "auto", pdev], timeout=8)
            except (subprocess.TimeoutExpired, OSError):
                break
            text = (p.stdout or "").lower()
            if ("device model" in text or '"model_name"' in text
                    or "model number" in text or "nvme" in text):
                out.append({"device": pdev, "directive": "",
                            "name": f"PhysicalDrive{i}", "interface": "ata"})
    # Linux last resort: look for well-known device nodes directly
    if sys.platform != "win32" and not out:
        import glob as _g
        devs = sorted(_g.glob("/dev/sd?") + _g.glob("/dev/nvme[0-9]n[0-9]")
                      + _g.glob("/dev/hd?") + _g.glob("/dev/sd?[0-9]"))
        bases = set()
        for d in devs:
            base = re.sub(r"\d+$", "", d)
            if base in bases:
                continue
            bases.add(base)
            out.append({"device": base, "directive": "",
                        "name": os.path.basename(base),
                        "interface": "nvme" if "nvme" in base else "ata"})
    return out


def _pretty_name(dev: str, iface: str) -> str:
    base = os.path.basename(dev.replace("\\", "/"))
    return base or dev


# ------------------------------------------------------------------ queries
def query_drive(device: str, name: str, interface: str,
                directive: str = "") -> DriveSnapshot:
    """Full query of one drive: info + health + attributes.

    Carries the scan's -d directive through, and retries with -d auto
    when autodetect fails ("Unable to detect device type") - that is the
    classic USB-bridge / controller situation.
    """
    snap = DriveSnapshot(key=name, device=device, name=name, interface=interface)
    exe = smartctl_path()
    base = [exe, "-a"]
    if directive:
        base += ["-d", directive]
    try:
        p = _run(base + [device], timeout=25)
    except subprocess.TimeoutExpired:
        snap.error = "smartctl timeout"
        return snap
    except OSError as e:
        snap.error = f"smartctl failed: {e}"
        return snap
    snap = parse_smartctl(p.stdout, p.returncode, snap)
    # smartctl prints "Unable to detect device type" to stdout OR stderr
    # depending on version; check both so the retry below triggers
    combined = (p.stdout or "") + (p.stderr or "")
    if "unable to detect device type" in combined.lower():
        snap.error = "unable to detect device type"
    # retry with -d auto when autodetect failed or nothing came back
    needs_retry = (
        "detect device type" in (snap.error or "")
        or (not snap.model and not snap.attrs and not snap.nvme_health
            and not snap.error)
    )
    if needs_retry and directive != "auto":
        try:
            p2 = _run([exe, "-a", "-d", "auto", device], timeout=25)
            snap2 = DriveSnapshot(key=name, device=device, name=name,
                                  interface=interface)
            snap2 = parse_smartctl(p2.stdout, p2.returncode, snap2)
            if snap2.model or snap2.attrs or snap2.nvme_health:
                return snap2
        except (subprocess.TimeoutExpired, OSError):
            pass
    return snap


# ------------------------------------------------------------------ parsing
def parse_smartctl(text: str, returncode: int, snap: DriveSnapshot) -> DriveSnapshot:
    """Fill snap from smartctl output. Prefers JSON (smartctl 7+ with -j),
    falls back to text parsing. returncode bits encode permission issues."""
    if not text.strip():
        snap.error = "no output from smartctl"
        if returncode != 0:
            snap.error += f" (exit {returncode})"
        return snap

    # Permission denied? smartctl exit code bit 2 = device open failed
    low = text.lower()
    if "permission denied" in low or "unable to detect device type" in low:
        if "unable to detect device type" in low:
            snap.error = "unable to detect device type"
            return snap
        snap.error = "permission denied - needs admin/root"
        return snap

    # ------- try JSON first ------------------------------------------------
    if text.lstrip().startswith("{"):
        try:
            _parse_json(json.loads(text), snap)
            _score(snap)
            return snap
        except (ValueError, KeyError, TypeError):
            pass  # fall through to text parsing

    _parse_text(text, snap)
    _score(snap)
    return snap


def _parse_json(j: dict, snap: DriveSnapshot) -> None:
    model = j.get("model_name") or j.get("model_family") or ""
    snap.model = str(model)
    snap.family = str(j.get("model_family") or "")
    snap.serial = str(j.get("serial_number") or "")
    snap.firmware = str(j.get("firmware_version") or "")
    if j.get("user_capacity", {}).get("bytes"):
        snap.capacity = int(j["user_capacity"]["bytes"])
    if j.get("logical_block_size") and j.get("user_capacity", {}).get("blocks"):
        pass  # capacity already in bytes

    st = j.get("smart_status", {})
    if isinstance(st, dict):
        snap.smart_status = "PASSED" if st.get("passed") else "FAILED"

    if "nvme_smart_health_information_log" in j:
        snap.interface = "nvme"
        nv = j["nvme_smart_health_information_log"]
        snap.nvme_health = {
            "critical_warning": nv.get("critical_warning", 0),
            "temperature_c": nv.get("temperature"),
            "available_spare": nv.get("available_spare"),
            "available_spare_threshold": nv.get("available_spare_threshold"),
            "percentage_used": nv.get("percentage_used"),
            "data_units_written": nv.get("data_units_written"),
            "data_units_read": nv.get("data_units_read"),
            "host_writes_gib": (nv.get("data_units_written") or 0) * 512000 / (1 << 30),
            "host_reads_gib": (nv.get("data_units_read") or 0) * 512000 / (1 << 30),
            "unsafe_shutdowns": nv.get("unsafe_shutdowns"),
            "media_errors": nv.get("media_errors"),
            "num_err_log_entries": nv.get("num_err_log_entries"),
            "power_cycles": nv.get("power_cycles"),
            "power_on_hours": nv.get("power_on_hours"),
        }
        t = nv.get("temperature")
        if t is not None:
            snap.temperature = float(t)
        snap.power_on_hours = nv.get("power_on_hours")
        snap.power_cycles = nv.get("power_cycles")
        snap.rotation = "NVMe"
        # normalize a few as pseudo-attrs so the UI can show chips uniformly
        pct = nv.get("percentage_used")
        if pct is not None:
            snap.attrs.append(SmartAttr(233, "Percentage Used", max(0, 100 - pct),
                                        max(0, 100 - pct), 10, str(pct) + "%", pct, "233"))
        me = nv.get("media_errors")
        if me is not None:
            snap.attrs.append(SmartAttr(198, "Media Errors", 100 if me == 0 else 60,
                                        100, 0, str(me), me, "198"))
        spare = nv.get("available_spare")
        thr = nv.get("available_spare_threshold")
        if spare is not None:
            snap.attrs.append(SmartAttr(170, "Available Spare", int(spare),
                                        int(spare), int(thr or 10), f"{spare}%",
                                        spare, "170"))
        return

    # ATA attribute table
    rr = j.get("rotation_rate")
    if rr == 0:
        snap.rotation = "SSD"
    elif rr:
        snap.rotation = f"HDD · {rr} rpm"
    for a in j.get("ata_smart_attributes", {}).get("table", []) or []:
        aid = a.get("id")
        raw = a.get("raw", {})
        rawv = raw.get("value")
        raws = raw.get("string", str(rawv if rawv is not None else ""))
        rawnum = rawv if isinstance(rawv, int) else _lead_int(raws)
        if aid == 194:
            # raw is "31 (Min/Max 20/45)" style; the leading int is temp
            t = _lead_int(raws)
            if t is not None and 0 < t < 120:
                snap.temperature = float(t)
        if aid == 9:
            snap.power_on_hours = _lead_int(raws)
        if aid == 12:
            snap.power_cycles = _lead_int(raws)
        snap.attrs.append(SmartAttr(
            aid=aid,
            name=a.get("name", "?"),
            value=a.get("value", 0),
            worst=a.get("worst", 0),
            thresh=a.get("thres", 0) or a.get("thresh", 0) or 0,
            raw_str=raws,
            raw_num=rawnum or 0,
            id_str=f"{aid:02d}",
        ))


def _parse_text(text: str, snap: DriveSnapshot) -> None:
    """Old-school text output parser (smartctl without -j support)."""
    section = None
    attr_re = re.compile(
        r"^\s*(\d+)\s+([\w\-\.]+)\s+0x[0-9a-fA-F]+\s+(\d+)\s+(\d+)\s+(\d+)"
        r"\s+[\w\-]+\s+[\w\-]+\s+\S+\s+(.+?)\s*$")
    for line in text.splitlines():
        s = line.strip()
        low = s.lower()
        if s.startswith("=== START OF INFORMATION SECTION"):
            section = "info"; continue
        if s.startswith("=== START OF READ SMART DATA SECTION"):
            section = "data"; continue
        if s.startswith("Vendor Specific SMART Attributes"):
            section = "attrs"; continue
        if s.startswith("SMART Error Log") or s.startswith("Device does not"):
            section = None

        if section == "info":
            m = re.match(r"(Device Model|Model Number|Model):\s+(.+)", s)
            if m and not snap.model:
                snap.model = m.group(2).strip()
            m = re.match(r"Model Family:\s+(.+)", s)
            if m and not snap.family:
                snap.family = m.group(1).strip()
            m = re.match(r"Serial Number:\s+(.+)", s)
            if m:
                snap.serial = m.group(1).strip()
            m = re.match(r"Firmware Version:\s+(.+)", s)
            if m:
                snap.firmware = m.group(1).strip()
            m = re.match(r"User Capacity:\s+([\d\.,]+) bytes", s)
            if m:
                snap.capacity = int(m.group(1).replace(",", "").replace(".", ""))
            m = re.match(r"Rotation Rate:\s+(.+)", s)
            if m:
                r = m.group(1).strip()
                if r.lower() == "solid state device":
                    snap.rotation = "SSD"
                else:
                    snap.rotation = "HDD · " + r
        elif s.startswith("SMART overall-health self-assessment test result"):
            snap.smart_status = "PASSED" if "PASSED" in s else "FAILED"
        elif section in ("attrs", "data"):
            m = attr_re.match(line)
            if m:
                aid = int(m.group(1))
                name, val, wor, thr = m.group(2), int(m.group(3)), int(m.group(4)), int(m.group(5))
                raws = m.group(6)
                rawid = _lead_int(raws) or 0
                if aid == 194 or (aid == 190 and snap.temperature is None):
                    t = _lead_int(raws)
                    if t is not None and 0 < t < 120:
                        snap.temperature = float(t)
                if aid == 9:
                    snap.power_on_hours = _lead_int(raws)
                if aid == 12:
                    snap.power_cycles = _lead_int(raws)
                snap.attrs.append(SmartAttr(aid, name, val, wor, thr, raws,
                                            rawid, f"{aid:02d}"))
    if snap.rotation == "" and snap.attrs:
        # heuristics: SSDs often expose 231/233/241/242, HDDs spin-up attrs
        ids = {a.aid for a in snap.attrs}
        snap.rotation = "SSD" if ids & {170, 171, 172, 173, 231, 233, 241} else "HDD"
    # nvme text output
    m = re.search(r"Composite Temperature:\s+(\d+)", text)
    if m and snap.temperature is None:
        snap.temperature = float(m.group(1))
    if "NVMe" in text or snap.key.startswith("nvme"):
        snap.rotation = "NVMe"
        m = re.search(r"Percentage Used:\s+(\d+)", text)
        if m:
            pct = int(m.group(1))
            snap.nvme_health["percentage_used"] = pct
            snap.attrs.append(SmartAttr(233, "Percentage Used", max(0, 100 - pct),
                                        max(0, 100 - pct), 10, f"{pct}%", pct, "233"))
        m = re.search(r"Power On Hours:\s+(\d+)", text)
        if m:
            snap.power_on_hours = int(m.group(1))
        m = re.search(r"Power Cycles:\s+(\d+)", text)
        if m:
            snap.power_cycles = int(m.group(1))
        m = re.search(r"Data Units Written:\s+([\d\.,]+)", text)
        if m:
            du = int(m.group(1).replace(",", ""))
            snap.nvme_health["host_writes_gib"] = du * 512000 / (1 << 30)


def _lead_int(s: str) -> int | None:
    """Leading integer of a raw string like '31 (0 0 0)' or '1.234.567'."""
    if s is None:
        return None
    m = re.match(r"\s*([\d\.,]+)", str(s))
    if not m:
        return None
    t = m.group(1).rstrip(".,")
    t = t.replace(".", "").replace(",", "")
    try:
        return int(t) if t else None
    except ValueError:
        return None


# ------------------------------------------------------------------ scoring
def _score(snap: DriveSnapshot) -> None:
    """Composite 0-100 health score + healthy/warning/failing verdict."""
    if snap.error:
        snap.overall_health = "unknown"
        snap.health_score = 0
        return

    if snap.smart_status == "FAILED":
        snap.overall_health = "failing"
        snap.health_score = 5
        return

    if snap.is_nvme() and snap.nvme_health:
        score = 100.0
        cw = snap.nvme_health.get("critical_warning", 0) or 0
        if cw:
            snap.overall_health = "failing"
            snap.health_score = 5
            return
        pct = snap.nvme_health.get("percentage_used")
        if pct is not None:
            score -= min(45.0, pct * 0.45)          # wear up to -45
        spare = snap.nvme_health.get("available_spare")
        sthr = snap.nvme_health.get("available_spare_threshold") or 10
        if spare is not None and spare < sthr * 2:
            score -= 30
        me = snap.nvme_health.get("media_errors") or 0
        score -= min(30.0, me * 2)
        snap.health_score = max(1, int(round(score)))
        snap.overall_health = "healthy" if snap.health_score >= 80 else (
            "warning" if snap.health_score >= 50 else "failing")
        return

    # ATA: penalize failing / near-failing critical attributes
    score = 100.0
    for a in snap.attrs:
        w = SCORE_ATTRS.get(a.aid)
        if not w:
            continue
        if a.failing:
            snap.overall_health = "failing"
            snap.health_score = max(1, min(snap.health_score, 15))
            return
        # distance below a "good" value of 100
        if a.thresh > 0 and a.value < 100:
            deficit = (100 - a.value) / max(1, 100 - a.thresh)  # 0..1
            score -= deficit * 35 * w
        elif a.value < 90:  # no threshold reported but lowish value
            score -= (100 - a.value) * 0.15 * w
        if a.raw_num and a.aid in (5, 196, 197, 198, 187) and a.raw_num > 0:
            score -= min(30.0, math.log10(a.raw_num + 1) * 8)
    snap.health_score = max(1, min(100, int(round(score))))
    if snap.smart_status == "UNKNOWN" and not snap.attrs:
        snap.overall_health = "unknown"
    else:
        snap.overall_health = "healthy" if snap.health_score >= 80 else (
            "warning" if snap.health_score >= 50 else "failing")


# ------------------------------------------------------------------ demo mode
DEMO_MODELS = [
    ("Samsung SSD 990 PRO 2TB", "SSD", 2_000_398_934_016),
    ("WD Blue WD40EZAZ 4TB", "HDD", 4_000_787_030_016),
    ("Seagate IronWolf NAS 8TB", "HDD", 8_001_563_222_528),
    ("SK hynix Platinum P41 1TB", "NVMe", 1_000_204_886_016),
    ("Crucial MX500 1TB", "SSD", 1_000_204_886_016),
    ("Samsung SSD 970 EVO Plus 500GB", "SSD", 500_107_862_016),
    ("Toshiba N300 6TB", "HDD", 6_001_325_932_544),
    ("Kingston KC3000 4TB", "NVMe", 4_001_563_222_016),
    ("WD Red Plus 8TB", "HDD", 8_001_563_222_528),
    ("SanDisk Ultra 3D 2TB", "SSD", 2_000_398_934_016),
    ("Seagate FireCuda 530 2TB", "NVMe", 2_000_398_934_016),
    ("Intel Optane 900P 480GB", "NVMe", 480_103_981_056),
]


def demo_drives(n: int = 8) -> list[dict]:
    out = []
    for i in range(min(n, len(DEMO_MODELS))):
        model, kind, cap = DEMO_MODELS[i]
        out.append({
            "device": f"/dev/dw{i}",
            "name": f"dw{i}",
            "directive": "",
            "interface": "nvme" if kind == "NVMe" else "ata",
        })
    return out


def demo_snapshot(meta: dict, idx: int, tick: int) -> DriveSnapshot:
    """Deterministic-but-lively fake drive data for demo & testing."""
    model, kind, cap = DEMO_MODELS[idx % len(DEMO_MODELS)]
    rng = random.Random(hash((idx, "base")) & 0xFFFFFFFF)
    base_temp = rng.uniform(30, 42)
    # visible wobble so the sparkline undulates between polls
    wobble = (math.sin(tick / 5.0 + idx * 2.1) * 2.2
              + math.sin(tick / 2.3 + idx) * 1.1)
    temp = max(22.0, base_temp + wobble + rng.uniform(-0.3, 0.3))

    profile = os.environ.get("DW_DEMO_PROFILE", "mixed")
    snap = DriveSnapshot(
        key=meta["name"], device=meta["device"], name=meta["name"],
        interface="nvme" if kind == "NVMe" else "ata",
        model=model, family="DiskWise Demo",
        # stable serial per model+index so hidden demo drives stay hidden
        # across restarts (mirrors real drives keeping their serials)
        serial=f"DW{idx:02d}{zlib.crc32(model.encode()) % 100000:05d}",
        capacity=cap, firmware=f"DW{rng.randrange(1, 9)}.{rng.randrange(10, 99)}",
        rotation=kind, smart_status="PASSED",
        temperature=round(temp, 1),
    )
    hours = rng.randrange(500, 30000)
    cycles = rng.randrange(50, 4000)
    snap.power_on_hours = hours
    snap.power_cycles = cycles

    if kind == "NVMe":
        pct_used = {0: 12, 4: 88, 5: 55}.get(idx, rng.randrange(3, 40))
        snap.nvme_health = {
            "critical_warning": 0,
            "temperature_c": snap.temperature,
            "available_spare": 100 if idx != 4 else 18,
            "available_spare_threshold": 10,
            "percentage_used": pct_used,
            "host_writes_gib": rng.randrange(5000, 90000),
            "host_reads_gib": rng.randrange(9000, 150000),
            "unsafe_shutdowns": rng.randrange(0, 30),
            "media_errors": 0,
            "power_on_hours": hours,
            "power_cycles": cycles,
        }
        snap.attrs.append(SmartAttr(233, "Percentage Used", 100 - pct_used,
                                    100 - pct_used, 10, f"{pct_used}%", pct_used, "233"))
        snap.attrs.append(SmartAttr(170, "Available Spare", 100 if idx != 4 else 18,
                                    100, 10, "100%", 100, "170"))
        snap.attrs.append(SmartAttr(198, "Media Errors", 100, 100, 0, "0", 0, "198"))
        snap.attrs.append(SmartAttr(232, "Endurance", 100 - pct_used // 2,
                                    100 - pct_used // 2, 5, f"{100 - pct_used // 2}%",
                                    100 - pct_used // 2, "232"))
    else:
        # one degraded HDD and one failing HDD for showcase
        realloc = 0
        pending = 0
        if profile == "mixed":
            if idx == 1:
                realloc = rng.randrange(8, 24)
            if idx == 2:
                realloc = 1368
                pending = 24
                snap.smart_status = "FAILED"
        table = [
            (1, "Raw_Read_Error_Rate", 200, 51, 0, rng.randrange(0, 5)),
            (5, "Reallocated_Sector_Ct", 100, 10, realloc, max(0, 100 - realloc)),
            (9, "Power_On_Hours", 98, 0, hours, 98),
            (10, "Spin_Retry_Count", 100, 60, 0 if idx != 2 else 90, 100 if idx != 2 else 62),
            (12, "Power_Cycle_Count", 99, 0, cycles, 99),
            (187, "Reported_Uncorrect", 100, 0, 0 if idx != 2 else 7, 100 if idx != 2 else 96),
            (188, "Command_Timeout", 100, 0, 0, 100),
            (190, "Airflow_Temperature_Cel", 71, 45, int(temp), 71),
            (194, "Temperature_Celsius", 69, 0, int(temp), 69),
            (196, "Reallocated_Event_Count", 100, 0, realloc, max(0, 100 - realloc)),
            (197, "Current_Pending_Sector", 100, 0, pending, max(0, 100 - pending)),
            (198, "Offline_Uncorrectable", 100, 0, pending, max(0, 100 - pending)),
        ]
        if kind == "SSD":
            wear = {3: 85, 5: 40}.get(idx, rng.randrange(2, 25))
            table += [
                (170, "Available_Reservd_Space", 100 - wear // 3, 10, 100 - wear // 3, 100 - wear // 3),
                (173, "Wear_Leveling_Count", 100 - wear, 10, wear, 100 - wear),
                (231, "SSD_Life_Left", 100 - wear, 5, 100 - wear, 100 - wear),
                (241, "Total_LBAs_Written", 99, 0, rng.randrange(10_000, 900_000), 99),
                (242, "Total_LBAs_Read", 99, 0, rng.randrange(20_000, 900_000), 99),
            ]
        for aid, name, v, thr, raw, vv in table:
            snap.attrs.append(SmartAttr(aid, name, vv, vv, thr, str(raw), raw, f"{aid:02d}"))

    _score(snap)
    return snap


# ------------------------------------------------------------------ polling
class DriveMonitor:
    """Background poller: scans once, then queries every drive each cycle.

    Usage:
        mon = DriveMonitor(cfg, on_refresh=callback)
        mon.start()            # thread
        mon.refresh_now()      # from UI
        mon.stop()
    Callback runs on the worker thread; the UI marshals via `after`.

    Hiding: cfg["hidden_ids"] is a set of drive identities (serial or
    WWN). Hidden drives are not queried or shown; the identity is stable
    across re-plugs (a USB drive keeps its serial), and across drive
    letter / device name changes.
    """

    def __init__(self, cfg: dict, on_refresh=None):
        self.cfg = cfg
        self.on_refresh = on_refresh      # fn(snapshots: list[DriveSnapshot], error: str|None)
        self._stop = False
        self._thread = None
        self._wakeup = __import__("threading").Event()
        self.drives_meta: list[dict] = []
        self.last_error: str | None = None
        self.last_snapshots: list[DriveSnapshot] = []
        self._scan_at = 0.0
        self._demo_tick = 0
        self.smartctl_missing = False   # True when scan failed: binary absent
        # serials discovered for hidden (missing) drives, so the UI can
        # still show "N hidden" and offer unhiding from Settings
        self.known_serials: dict[str, dict] = {}   # serial -> {name, model, id}

    # ---------------- lifecycle
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop = False
        import threading
        self._thread = threading.Thread(target=self._loop, name="dw-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True
        self._wakeup.set()

    def refresh_now(self):
        self._wakeup.set()

    # ---------------- identity
    @staticmethod
    def drive_identity(snap: DriveSnapshot) -> str:
        """Stable per-drive identity: serial if known, else WWN, else device."""
        for cand in (snap.serial, getattr(snap, "wwn", "") or "", snap.device):
            c = (cand or "").strip()
            if c:
                return c
        return snap.key

    def hidden_ids(self) -> set:
        h = self.cfg.get("hidden_ids")
        if isinstance(h, (list, tuple, set)):
            return {str(x) for x in h}
        return set()

    # ---------------- internals
    def _loop(self):
        cycle = 0
        while not self._stop:
            try:
                self._cycle()
                cycle += 1
            except Exception as e:  # never let the thread die
                self.last_error = f"monitor error: {e}"
            if self._stop:
                break
            interval = max(2, int(self.cfg.get("update_interval", 5)))
            # first polls come fast so the sparklines/charts fill quickly
            if cycle < 5:
                interval = min(interval, 1)
            self._wakeup.wait(timeout=interval)
            self._wakeup.clear()

    def _cycle(self):
        demo = bool(self.cfg.get("demo_mode"))
        err = None
        snaps: list[DriveSnapshot] = []
        hidden = self.hidden_ids()

        if demo:
            if not self.drives_meta:
                self.drives_meta = demo_drives(8)
            self._demo_tick += 1
            for i, meta in enumerate(self.drives_meta):
                s = demo_snapshot(meta, i, self._demo_tick)
                if self.drive_identity(s) in hidden:
                    self._remember_hidden(s)
                    continue
                snaps.append(s)
        else:
            now = time.time()
            if now - self._scan_at > SCAN_CACHE_SECONDS or not self.drives_meta:
                try:
                    found = scan_drives(self.cfg)
                    self.drives_meta = found
                    self._scan_at = now
                except SmartctlError as e:
                    err = str(e)
                    self.drives_meta = []
                    self.smartctl_missing = bool(getattr(e, "missing", False))
                except Exception as e:
                    err = f"scan failed: {e}"
            if not self.drives_meta and not err:
                err = ("No drives found."
                       if is_elevated() or not needs_elevation_hint()
                       else elevation_hint())
            for meta in self.drives_meta:
                s = query_drive(meta["device"], meta["name"], meta["interface"],
                                meta.get("directive", ""))
                if self.drive_identity(s) in hidden:
                    self._remember_hidden(s)
                    continue
                snaps.append(s)
                self._remember_visible(s)

        # preserve history across polls; seed new drives with a short
        # synthetic wave so the sparkline reads as a chart immediately
        prev = {s.key: s for s in self.last_snapshots}
        keep = int(self.cfg.get("sparkline_points", 40))
        for s in snaps:
            olds = prev.get(s.key)
            hist = list(olds.temp_history) if olds else []
            if s.temperature is not None:
                if not hist:  # first sighting: backfill a gentle wave
                    hist = [s.temperature + math.sin(i / 2.2) * 1.3
                            for i in range(8, 0, -1)]
                hist.append(s.temperature)
            s.temp_history = hist[-keep:]
        self.last_snapshots = snaps
        self.last_error = err
        if self.on_refresh:
            try:
                self.on_refresh(snaps, err)
            except Exception:
                pass

    # ---------------- hidden bookkeeping
    def _remember_hidden(self, s: DriveSnapshot):
        ident = self.drive_identity(s)
        self.known_serials[ident] = {
            "id": ident, "name": s.name, "model": s.model or s.device,
        }

    def _remember_visible(self, s: DriveSnapshot):
        ident = self.drive_identity(s)
        self.known_serials[ident] = {
            "id": ident, "name": s.name, "model": s.model or s.device,
        }


def needs_elevation_hint() -> bool:
    """Should the empty-state mention elevation? (non-elevated on real OS)."""
    return not is_elevated()
