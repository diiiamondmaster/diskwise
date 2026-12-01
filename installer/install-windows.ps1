# DiskWise - SMART disk health dashboard
# Windows: install to %LOCALAPPDATA%\DiskWise + Start Menu shortcut
# Requires: Python 3.9+ with tkinter (python.org installer includes it)
$ErrorActionPreference = "Stop"

$InstallDir = Join-Path $env:LOCALAPPDATA "DiskWise"
$Repo = "diiiamondmaster/diskwise"
$ZipUrl = "https://github.com/$Repo/releases/latest/download/DiskWise-win64.zip"

Write-Host "==> DiskWise installer for Windows" -ForegroundColor Cyan

# ---- 1. Python check -------------------------------------------------------
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command py -ErrorAction SilentlyContinue }
if (-not $py) {
    Write-Host "Python is not installed (or not on PATH)." -ForegroundColor Red
    Write-Host "  winget install Python.Python.3.12   <- run this, then re-run the installer" -ForegroundColor Yellow
    Write-Host "  (or download from https://www.python.org/downloads/ and tick 'Add to PATH')"
    exit 1
}
& $py.Source --version

# ---- 2. smartmontools check (warn only; app shows a hint too) --------------
$smart = Get-Command smartctl -ErrorAction SilentlyContinue
if (-not $smart) {
    Write-Host "==> smartmontools not found (DiskWise needs it to read SMART data)." -ForegroundColor Yellow
    Write-Host "    Installing via winget..."
    winget install --id smartmontools.smartmontools --accept-source-agreements --accept-package-agreements 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "    Could not auto-install. Later: winget install smartmontools.smartmontools" -ForegroundColor Yellow
        Write-Host "    Or grab the ZIP from https://www.smartmontools.org/wiki/Download"
    }
    # refresh PATH for this session
    $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("PATH", "User")
}

# ---- 3. download the release zip ------------------------------------------
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$tmp = Join-Path $env:TEMP "DiskWise-win64.zip"
Write-Host "==> Downloading $ZipUrl"
try {
    Invoke-WebRequest -Uri $ZipUrl -OutFile $tmp -UseBasicParsing
} catch {
    Write-Host "Download failed: $_" -ForegroundColor Red
    exit 1
}

# ---- 4. extract (Win10+ ships with tar; fall back to Expand-Archive) -------
Write-Host "==> Extracting to $InstallDir"
tar -xf $tmp -C $InstallDir
if ($LASTEXITCODE -ne 0) {
    Expand-Archive -Path $tmp -DestinationPath $InstallDir -Force
}
Remove-Item $tmp -Force -ErrorAction SilentlyContinue

# ---- 5. Start Menu shortcut -------------------------------------------------
$sm = Join-Path ([Environment]::GetFolderPath("Programs")) "DiskWise.lnk"
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($sm)
$sc.TargetPath = Join-Path $InstallDir "DiskWise.bat"
$sc.WorkingDirectory = $InstallDir
$sc.Description = "DiskWise - SMART disk health dashboard"
$sc.Save()
Write-Host "==> Start Menu shortcut created: $sm"

Write-Host ""
Write-Host "Done! Launch DiskWise from the Start Menu (or run $InstallDir\DiskWise.bat)" -ForegroundColor Green
Write-Host "Tip: right-click the .bat -> Run as administrator for full SMART data."
