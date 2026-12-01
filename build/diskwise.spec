# DiskWise PyInstaller spec - used by the release workflow.
# Builds a windowed single-file app for the current platform.
# (built on windows-latest and ubuntu-latest runners by .github/workflows/release.yml)
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("diskwise")

a = Analysis(
    ["entry.py"],
    pathex=["../src"],
    binaries=[],
    datas=[],
    # UAC manifest: requireAdministrator (SMART needs an elevated
    # handle) + per-monitor DPI awareness, baked into the exe so
    # DiskWise.exe itself triggers UAC - no launcher .bat needed.
    manifest="diskwise.manifest",
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter.test", "test", "unittest", "pydoc_data"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="DiskWise",
    debug=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    icon=None,  # set "assets/icon.ico" when an icon is added
)
