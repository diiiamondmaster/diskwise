@echo off
rem DiskWise launcher (Windows, running from source)
rem Starts DiskWise; if smartmontools is missing it prints install help.
setlocal
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw -m diskwise
    goto :eof
)
where python >nul 2>nul
if %errorlevel%==0 (
    start "" python -m diskwise
    goto :eof
)
echo.
echo Python was not found. Install Python 3.9+ from https://www.python.org/downloads/
echo (check "Add python.exe to PATH" during setup), then run this file again.
echo.
pause
