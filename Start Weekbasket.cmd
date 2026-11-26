@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -m weekbasket --port 0 --open
) else (
    python -m weekbasket --port 0 --open
)
if errorlevel 1 pause
