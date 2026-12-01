# DiskWise PyInstaller spec - used by the release workflow.
# Builds a windowed single-file app for the current platform.
# (built on windows-latest and ubuntu-22.04 runners by .github/workflows/release.yml)
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("diskwise")

a = Analysis(
    ["entry.py"],
    pathex=["../src"],
    binaries=[],
    datas=[],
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
    # Always-admin: PyInstaller rewrites requestedExecutionLevel from the
    # uac_admin flag (the manifest XML's level is overridden), so set it
    # here; the manifest file still supplies the PerMonitorV2 DPI section.
    uac_admin=True,
    manifest="diskwise.manifest",
)
