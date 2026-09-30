@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo.
echo =========================================================
echo   HOS Scraper Master - Launcher
echo =========================================================
echo.

REM Check Python
where python >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python is not installed or not on PATH.
    echo Install Python 3.10+ from https://python.org and try again.
    pause
    exit /b 1
)

REM Re-install deps if requirements.txt is newer than the marker, OR if marker is missing
set NEEDS_INSTALL=0
if not exist ".deps_installed" set NEEDS_INSTALL=1

if exist ".deps_installed" (
    for %%i in (requirements.txt) do set REQ_TIME=%%~ti
    for %%i in (.deps_installed) do set MARKER_TIME=%%~ti
    REM Simple heuristic: if marker exists but is empty, force reinstall
    for %%A in (.deps_installed) do if %%~zA EQU 0 set NEEDS_INSTALL=1
)

REM Also force reinstall if brotli/zstandard isn't importable
python -c "import brotli, zstandard" >nul 2>nul
if errorlevel 1 set NEEDS_INSTALL=1

if "%NEEDS_INSTALL%"=="1" (
    echo Installing dependencies ^(~30 sec^)...
    python -m pip install --upgrade pip --quiet
    python -m pip install -r requirements.txt --quiet
    if errorlevel 1 (
        echo ERROR: Could not install dependencies.
        pause
        exit /b 1
    )
    echo done > .deps_installed
    echo Dependencies installed.
)

echo.
echo Starting server at http://localhost:5050
echo Press CTRL+C in this window to stop.
echo.

start "" http://localhost:5050
python -m uvicorn main:app --host 0.0.0.0 --port 5050

pause
