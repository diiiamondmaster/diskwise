#!/usr/bin/env python3
"""Sanity-check the release packaging without real PyInstaller.

Verifies what the release zip will contain for BOTH platforms and that
the launcher scripts are byte-correct (CRLF for .bat).  Run from repo root.
"""
import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
ok = True


def check(name, cond, extra=""):
    global ok
    print(("  ok  " if cond else " FAIL ") + name + (f"  {extra}" if extra else ""))
    ok = ok and bool(cond)


print("== repo tree essentials ==")
for f in ["src/diskwise/app.py", "src/diskwise/__main__.py", "src/diskwise/smart.py",
          "src/diskwise/updater.py", "launcher.bat", "launcher.sh",
          "installer/install-windows.ps1", "installer/install-linux.sh",
          "build/diskwise.spec", ".github/workflows/release.yml",
          "tests/test_engine.py", "tests/ui_harness.py"]:
    check(f, (ROOT / f).exists())

print("== launcher.bat is CRLF ==")
data = (ROOT / "launcher.bat").read_bytes()
check("no lone LF", data.count(b"\n") == data.count(b"\r\n"),
      f"{data.count(b'\n')} LF / {data.count(b'\r\n')} CRLF")

print("== module imports cleanly ==")
sys.path.insert(0, str(ROOT / "src"))
import diskwise  # noqa
from diskwise import app, smart, ui, updater, widgets, theme, config, drive  # noqa
check("all modules import", True)
check("version set", diskwise.VERSION.count(".") == 2, diskwise.VERSION)

print("== updater targets this repo ==")
check("repo owner", updater.REPO_OWNER == "diiiamondmaster")
check("repo name", updater.REPO_NAME == "diskwise")
check("asset suffix fn", updater.asset_platform_suffix() == "linux64")

print("== zip staging simulation ==")
# what installers expect inside the zips:
#   win64: DiskWise.exe + DiskWise.bat
#   linux64: DiskWise + diskwise.sh
# The Actions workflow builds these; here we validate the scripts it embeds.
import re
wf = (ROOT / ".github/workflows/release.yml").read_text()
check("win zip has exe+bat", "Copy-Item build/dist/DiskWise.exe" in wf
      and "DiskWise.bat" in wf)
check("linux zip has binary+sh", "cp build/dist/DiskWise staging/" in wf
      and "diskwise.sh" in wf)
spec = (ROOT / "build/diskwise.spec").read_text()
check("exe manifest requires admin", 'manifest="diskwise.manifest"' in spec
      and "uac_admin=True" in spec
      and (ROOT / "build/diskwise.manifest").exists()
      and "requireAdministrator" in (ROOT / "build/diskwise.manifest").read_text())
check("manifest has dpi awareness", "PerMonitorV2" in
      (ROOT / "build/diskwise.manifest").read_text())
check("linux sh re-execs sudo", "exec sudo -E" in wf)
check("release attaches both zips", "DiskWise-win64.zip" in wf
      and "DiskWise-linux64.zip" in wf)
check("tests gate the build", "test_engine.py" in wf)

print("== installer script contents ==")
ps1 = (ROOT / "installer/install-windows.ps1").read_text()
check("ps1 downloads win zip", "DiskWise-win64.zip" in ps1)
check("ps1 makes shortcut", "CreateShortcut" in ps1)
sh = (ROOT / "installer/install-linux.sh").read_text()
check("sh downloads linux zip", "DiskWise-linux64.zip" in sh)
check("sh installs to opt dir", ".local/opt/diskwise" in sh)

print()
print("ALL OK" if ok else "FAILURES PRESENT")
sys.exit(0 if ok else 1)
